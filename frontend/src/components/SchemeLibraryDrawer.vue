<script setup lang="ts">
import { ref, computed, onMounted, onUnmounted } from 'vue'
import { useUserStore } from '../store'
import { matchesSemanticSearch } from '../utils/semanticSearch'
import {
  authApi,
  contentionApi,
  type PeerUser,
  type SchemeKind,
  type SchemeVisibility,
  type ContentionSchemeItem,
  type ContentionSchemeUpsertPayload,
  type VictimWorkloadSpec,
  type CoreInterfererSpec,
  type BatchQueuedConfig,
} from '../api/client'

const props = defineProps<{
  expanded: boolean
  currentBoardLlcKb?: number
  currentBoardCores?: number
}>()

const emit = defineEmits<{
  (e: 'update:expanded', val: boolean): void
  (
    e: 'apply-single',
    payload: {
      name: string
      rounds: number
      collectPmu: boolean
      victim?: VictimWorkloadSpec
      interferers: CoreInterfererSpec[]
      overrideFullCSource?: string
    },
  ): void
  (
    e: 'enqueue-batch',
    payload: {
      schemeName: string
      configs: BatchQueuedConfig[]
    },
  ): void
  (e: 'request-save-current'): void
  (
    e: 'schemes-synced',
    payload: {
      counts: { all: number; mine: number; shared_to_me: number; platform: number }
      schemes: ContentionSchemeItem[]
    },
  ): void
  (e: 'toast', msg: string): void
}>()

const userStore = useUserStore()

const loading = ref(false)
const errMsg = ref('')
// 两级层级分类菜单：一级可见范围 -> 二级方案形态
const activeScope = ref<'all' | 'mine' | 'shared_to_me' | 'platform'>('all')
const activeKindFilter = ref<'all' | 'single' | 'suite'>('all')
const keyword = ref('')
const counts = ref({ all: 0, mine: 0, shared_to_me: 0, platform: 0 })
const allSchemes = ref<ContentionSchemeItem[]>([])
const peers = ref<PeerUser[]>([])

// 渐进披露状态：默认只显示方案名；悬停显示概括；点击 ▸ 或按 Alt+E 展开完整详情
const expandedIds = ref<Record<number, boolean>>({})
const hoveredSchemeId = ref<number | null>(null)
const selectedSchemeId = ref<number | null>(null)

// 保存 / 编辑 / 分享弹窗状态
const modalOpen = ref(false)
const modalMode = ref<'create' | 'edit' | 'share_only'>('create')
const editingSchemeId = ref<number | null>(null)
const saving = ref(false)
const modalErr = ref('')

const formName = ref('')
const formDesc = ref('')
const formTags = ref('')
const formType = ref<SchemeKind>('single')
const formRefLlcKb = ref(1024)
const formRefCores = ref(4)
const formRounds = ref(6)
const formCollectPmu = ref(false)
const formVisibility = ref<SchemeVisibility>('private')
const formSharedUserIds = ref<number[]>([])
const formPayload = ref<ContentionSchemeUpsertPayload['payload']>({})

const availableTeammates = computed(() => {
  const myId = userStore.userInfo?.id
  return peers.value.filter((u) => u.id !== myId)
})

const scopeScopedSchemes = computed(() =>
  allSchemes.value.filter((sc) => {
    if (activeScope.value === 'mine' && !sc.is_owner) return false
    if (activeScope.value === 'shared_to_me' && (sc.is_owner || sc.visibility !== 'shared')) {
      return false
    }
    if (activeScope.value === 'platform' && sc.visibility !== 'platform') return false
    return true
  }),
)

const kindCountsInScope = computed(() => {
  const list = scopeScopedSchemes.value
  return {
    all: list.length,
    single: list.filter((x) => x.scheme_type === 'single').length,
    suite: list.filter((x) => x.scheme_type === 'suite').length,
  }
})

const filteredSchemes = computed(() => {
  const kw = keyword.value.trim().toLowerCase()
  return scopeScopedSchemes.value.filter((sc) => {
    if (activeKindFilter.value !== 'all' && sc.scheme_type !== activeKindFilter.value) return false
    if (!kw) return true
    const hay = [
      sc.name,
      sc.description,
      sc.owner_name,
      sc.owner_username,
      sc.summary_line,
      ...(sc.channels || []),
      ...sc.tags,
    ].join(' ')
    return matchesSemanticSearch(hay, kw)
  })
})

function visibilityLabel(vis: SchemeVisibility): string {
  if (vis === 'platform') return '全平台公开'
  if (vis === 'shared') return '团队定向共享'
  return '个人私有'
}

function buildHoverBrief(sc: ContentionSchemeItem): string {
  const kindTxt = sc.scheme_type === 'suite' ? `多组测试套件 (${sc.config_count}组)` : `单组逐核配置 (${sc.rounds}轮)`
  const chTxt = sc.channels?.length ? `通道: ${sc.channels.join(' / ')}` : sc.summary_line
  return `${kindTxt} · ${visibilityLabel(sc.visibility)}\n${chTxt}\n点击名称直接载入 · 点 ▸ 或按 Alt+E 展开详情`
}

function toggleDetail(id: number) {
  expandedIds.value = {
    ...expandedIds.value,
    [id]: !expandedIds.value[id],
  }
}

function toggleAllDetails() {
  const list = filteredSchemes.value
  if (!list.length) return
  const anyClosed = list.some((s) => !expandedIds.value[s.id])
  const next: Record<number, boolean> = { ...expandedIds.value }
  for (const s of list) {
    next[s.id] = anyClosed
  }
  expandedIds.value = next
}

function onKeydown(ev: KeyboardEvent) {
  if (!props.expanded || modalOpen.value) return
  const tag = (ev.target as HTMLElement | null)?.tagName
  const inInput = tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT'
  if (ev.altKey && ev.code === 'KeyE') {
    ev.preventDefault()
    if (ev.shiftKey) {
      toggleAllDetails()
      return
    }
    const targetId =
      hoveredSchemeId.value ?? selectedSchemeId.value ?? filteredSchemes.value[0]?.id ?? null
    if (targetId !== null) {
      toggleDetail(targetId)
    }
  } else if (!inInput && hoveredSchemeId.value !== null && ev.key.toLowerCase() === 'd') {
    ev.preventDefault()
    toggleDetail(hoveredSchemeId.value)
  }
}

async function loadPeersOnce() {
  if (peers.value.length > 0) return
  try {
    const res = await authApi.peers()
    peers.value = res.data
  } catch {
    // 忽略非关键错误
  }
}

async function refreshSchemes() {
  loading.value = true
  errMsg.value = ''
  try {
    const res = await contentionApi.listSchemes('all')
    counts.value = res.data.counts
    allSchemes.value = res.data.schemes
    emit('schemes-synced', {
      counts: res.data.counts,
      schemes: res.data.schemes,
    })
  } catch (err: any) {
    errMsg.value = `加载争用方案库失败：${err.response?.data?.detail || err.message}`
  } finally {
    loading.value = false
  }
}

export interface SaveSchemeDraft {
  name: string
  description?: string
  tags?: string
  schemeType: SchemeKind
  refLlcKb?: number
  refCores?: number
  rounds?: number
  collectPmu?: boolean
  defaultVisibility?: SchemeVisibility
  payload: ContentionSchemeUpsertPayload['payload']
}

async function openSaveDialog(draft: SaveSchemeDraft) {
  await loadPeersOnce()
  modalMode.value = 'create'
  editingSchemeId.value = null
  modalErr.value = ''
  formName.value = draft.name || '自定义多核争用方案'
  formDesc.value = draft.description || ''
  formTags.value = draft.tags || ''
  formType.value = draft.schemeType
  formRefLlcKb.value = draft.refLlcKb || props.currentBoardLlcKb || 1024
  formRefCores.value = draft.refCores || props.currentBoardCores || 4
  formRounds.value = draft.rounds || 6
  formCollectPmu.value = Boolean(draft.collectPmu)
  formVisibility.value = draft.defaultVisibility || 'private'
  formSharedUserIds.value = []
  formPayload.value = JSON.parse(JSON.stringify(draft.payload || {}))
  modalOpen.value = true
}

async function openShareOrEditModal(sc: ContentionSchemeItem, shareOnly = false) {
  await loadPeersOnce()
  modalMode.value = shareOnly ? 'share_only' : 'edit'
  editingSchemeId.value = sc.id
  modalErr.value = ''
  formName.value = sc.name
  formDesc.value = sc.description
  formTags.value = sc.tags.join(', ')
  formType.value = sc.scheme_type
  formRefLlcKb.value = sc.ref_llc_kb
  formRefCores.value = sc.ref_cores
  formRounds.value = sc.rounds
  formCollectPmu.value = sc.collect_pmu
  formVisibility.value = sc.visibility
  formSharedUserIds.value = [...sc.shared_user_ids]
  formPayload.value = JSON.parse(JSON.stringify(sc.payload || {}))
  modalOpen.value = true
}

function toggleSharedUser(uid: number) {
  const idx = formSharedUserIds.value.indexOf(uid)
  if (idx >= 0) {
    formSharedUserIds.value.splice(idx, 1)
  } else {
    formSharedUserIds.value.push(uid)
  }
}

async function submitModal() {
  modalErr.value = ''
  if (modalMode.value !== 'share_only' && !formName.value.trim()) {
    modalErr.value = '请填写争用方案名称'
    return
  }
  if (formVisibility.value === 'shared' && formSharedUserIds.value.length === 0) {
    modalErr.value = '定向分享请至少勾选 1 位团队成员；若希望全员可用请选择「发布到整个平台」'
    return
  }

  saving.value = true
  try {
    if (modalMode.value === 'share_only' && editingSchemeId.value) {
      const res = await contentionApi.shareScheme(editingSchemeId.value, {
        visibility: formVisibility.value,
        shared_user_ids: formVisibility.value === 'shared' ? formSharedUserIds.value : [],
      })
      emit('toast', `已更新方案「${res.data.name}」共享状态为：${visibilityLabel(res.data.visibility)}`)
    } else if (modalMode.value === 'edit' && editingSchemeId.value) {
      const res = await contentionApi.updateScheme(editingSchemeId.value, {
        name: formName.value.trim(),
        description: formDesc.value.trim(),
        tags: formTags.value.trim(),
        scheme_type: formType.value,
        ref_llc_kb: formRefLlcKb.value,
        ref_cores: formRefCores.value,
        rounds: formRounds.value,
        collect_pmu: formCollectPmu.value,
        payload: formPayload.value,
        visibility: formVisibility.value,
        shared_user_ids: formVisibility.value === 'shared' ? formSharedUserIds.value : [],
      })
      emit('toast', `已保存争用方案「${res.data.name}」`)
    } else {
      const res = await contentionApi.createScheme({
        name: formName.value.trim(),
        description: formDesc.value.trim(),
        tags: formTags.value.trim(),
        scheme_type: formType.value,
        ref_llc_kb: formRefLlcKb.value,
        ref_cores: formRefCores.value,
        rounds: formRounds.value,
        collect_pmu: formCollectPmu.value,
        payload: formPayload.value,
        visibility: formVisibility.value,
        shared_user_ids: formVisibility.value === 'shared' ? formSharedUserIds.value : [],
      })
      emit('toast', `已将方案「${res.data.name}」保存至平台`)
    }
    modalOpen.value = false
    await refreshSchemes()
  } catch (err: any) {
    modalErr.value = err.response?.data?.detail || err.message || '保存失败'
  } finally {
    saving.value = false
  }
}

async function handleApplyScheme(sc: ContentionSchemeItem) {
  selectedSchemeId.value = sc.id
  contentionApi.markSchemeUsed(sc.id).catch(() => {})
  sc.use_count = (sc.use_count || 0) + 1
  if (sc.scheme_type === 'suite') {
    handleEnqueueSuite(sc)
    return
  }
  const ifs = sc.payload.interferers || []
  emit('apply-single', {
    name: sc.name,
    rounds: sc.rounds || 6,
    collectPmu: sc.collect_pmu,
    victim: sc.payload.victim,
    interferers: JSON.parse(JSON.stringify(ifs)),
    overrideFullCSource: sc.payload.override_full_c_source || '',
  })
}

function handleEnqueueSuite(sc: ContentionSchemeItem) {
  selectedSchemeId.value = sc.id
  contentionApi.markSchemeUsed(sc.id).catch(() => {})
  if (sc.scheme_type === 'suite') {
    const rawCfgs = sc.payload.configs || []
    const mapped: BatchQueuedConfig[] = rawCfgs.map((c, idx) => ({
      id: `scheme_${sc.id}_${Date.now()}_${idx}`,
      label: c.label || `${sc.name} #${idx + 1}`,
      source_tag: sc.visibility === 'platform' ? 'PLATFORM' : 'SAVED',
      interferers: JSON.parse(JSON.stringify(c.interferers || [])),
    }))
    emit('enqueue-batch', { schemeName: sc.name, configs: mapped })
  } else {
    const ifs = sc.payload.interferers || []
    emit('enqueue-batch', {
      schemeName: sc.name,
      configs: [
        {
          id: `scheme_${sc.id}_${Date.now()}`,
          label: sc.name,
          source_tag: sc.visibility === 'platform' ? 'PLATFORM' : 'SAVED',
          interferers: JSON.parse(JSON.stringify(ifs)),
        },
      ],
    })
  }
}

async function handleCloneScheme(sc: ContentionSchemeItem) {
  try {
    const res = await contentionApi.cloneScheme(sc.id)
    emit('toast', `已克隆为您的私有方案：「${res.data.name}」`)
    await refreshSchemes()
  } catch (err: any) {
    errMsg.value = `克隆失败：${err.response?.data?.detail || err.message}`
  }
}

async function handleQuickPublishPlatform(sc: ContentionSchemeItem) {
  try {
    await contentionApi.shareScheme(sc.id, {
      visibility: 'platform',
      shared_user_ids: [],
    })
    emit('toast', `已将方案「${sc.name}」公开发布至全平台方案库`)
    await refreshSchemes()
  } catch (err: any) {
    errMsg.value = `发布失败：${err.response?.data?.detail || err.message}`
  }
}

async function handleDeleteScheme(sc: ContentionSchemeItem) {
  if (!confirm(`确定删除争用方案「${sc.name}」吗？`)) return
  try {
    await contentionApi.deleteScheme(sc.id)
    emit('toast', `已删除争用方案「${sc.name}」`)
    await refreshSchemes()
  } catch (err: any) {
    errMsg.value = `删除失败：${err.response?.data?.detail || err.message}`
  }
}

onMounted(() => {
  refreshSchemes()
  window.addEventListener('keydown', onKeydown)
})

onUnmounted(() => {
  window.removeEventListener('keydown', onKeydown)
})

defineExpose({
  openSaveDialog,
  refreshSchemes,
})
</script>

<template>
  <div>
    <!-- 按需展开的层级化争用方案库（默认仅展示方案名；悬停看概括；点 ▸ 或按 Alt+E 展开完整详情） -->
    <div v-if="expanded" class="scheme-drawer">
      <div class="sd-toolbar">
        <div class="sd-title-area">
          <strong>争用方案库</strong>
          <span class="sd-hint">
            指向悬停看概括 · 点击 <code>▸</code> 或按 <kbd>Alt+E</kbd> 展开详情（<kbd>Alt+Shift+E</kbd> 全部展开/收起）
          </span>
        </div>

        <div class="sd-right">
          <input
            v-model="keyword"
            class="sd-search"
            placeholder="检索方案名..."
          />
          <button type="button" class="sd-btn" @click="toggleAllDetails">展开/收起全部</button>
          <button type="button" class="sd-btn primary" @click="emit('request-save-current')">
            + 保存当前为方案
          </button>
          <button type="button" class="sd-btn" @click="emit('update:expanded', false)">
            关闭
          </button>
        </div>
      </div>

      <div v-if="errMsg" class="sd-err">
        <span>{{ errMsg }}</span>
        <button type="button" @click="errMsg = ''">✕</button>
      </div>

      <!-- 左树右列：清晰两级分类菜单 + 极简纯方案名列表 -->
      <div class="sd-body">
        <aside class="sd-tree">
          <div class="sdt-sec-lbl">一级 · 来源范围</div>
          <button
            type="button"
            class="sdt-l1"
            :class="{ active: activeScope === 'all' }"
            @click="activeScope = 'all'"
          >
            <span>全部方案</span>
            <small>{{ counts.all }}</small>
          </button>
          <button
            type="button"
            class="sdt-l1"
            :class="{ active: activeScope === 'mine' }"
            @click="activeScope = 'mine'"
          >
            <span>我的私有方案</span>
            <small>{{ counts.mine }}</small>
          </button>
          <button
            type="button"
            class="sdt-l1"
            :class="{ active: activeScope === 'shared_to_me' }"
            @click="activeScope = 'shared_to_me'"
          >
            <span>团队共享给我</span>
            <small>{{ counts.shared_to_me }}</small>
          </button>
          <button
            type="button"
            class="sdt-l1"
            :class="{ active: activeScope === 'platform' }"
            @click="activeScope = 'platform'"
          >
            <span>全平台公开库</span>
            <small>{{ counts.platform }}</small>
          </button>

          <div class="sdt-sec-lbl sub">二级 · 方案形态</div>
          <div class="sdt-l2-rail">
            <button
              type="button"
              class="sdt-l2"
              :class="{ active: activeKindFilter === 'all' }"
              @click="activeKindFilter = 'all'"
            >
              全部形态 ({{ kindCountsInScope.all }})
            </button>
            <button
              type="button"
              class="sdt-l2"
              :class="{ active: activeKindFilter === 'single' }"
              @click="activeKindFilter = 'single'"
            >
              单组逐核配置 ({{ kindCountsInScope.single }})
            </button>
            <button
              type="button"
              class="sdt-l2"
              :class="{ active: activeKindFilter === 'suite' }"
              @click="activeKindFilter = 'suite'"
            >
              多组批量套件 ({{ kindCountsInScope.suite }})
            </button>
          </div>
        </aside>

        <div class="sd-list-wrap">
          <div v-if="filteredSchemes.length === 0" class="sd-empty">
            当前分类下暂无方案，可点击右上角「+ 保存当前为方案」创建。
          </div>

          <div v-else class="sd-clean-list">
            <div
              v-for="sc in filteredSchemes"
              :key="sc.id"
              class="sc-row-card"
              :class="{
                selected: selectedSchemeId === sc.id,
                open: !!expandedIds[sc.id],
              }"
              @mouseenter="hoveredSchemeId = sc.id"
              @mouseleave="hoveredSchemeId = hoveredSchemeId === sc.id ? null : hoveredSchemeId"
            >
              <!-- 默认静止态：仅展示方案名 + 右侧展开键（悬停弹出精炼概括气泡） -->
              <div
                class="sc-name-bar"
                :data-hover-tip="expandedIds[sc.id] ? undefined : buildHoverBrief(sc)"
                data-hover-pos="left"
                @click="handleApplyScheme(sc)"
              >
                <span class="sc-dot" :class="sc.scheme_type"></span>
                <span class="sc-only-name">{{ sc.name }}</span>

                <div class="sc-bar-right" @click.stop>
                  <button
                    type="button"
                    class="sc-apply-link"
                    @click="handleApplyScheme(sc)"
                  >
                    {{ sc.scheme_type === 'suite' ? '导入批跑' : '载入' }}
                  </button>
                  <button
                    type="button"
                    class="sc-expand-btn"
                    :title="expandedIds[sc.id] ? '收起详情 (Alt+E)' : '展开方案详细信息 (Alt+E)'"
                    @click="toggleDetail(sc.id)"
                  >
                    {{ expandedIds[sc.id] ? '▾ 收起' : '▸ 详情' }}
                  </button>
                </div>
              </div>

              <!-- 仅在点击「▸ 详情」或按下快捷键 Alt+E 后展开的完整详细信息与管理操作 -->
              <div v-if="expandedIds[sc.id]" class="sc-detail-drawer">
                <div class="sdd-meta">
                  <span class="vis-pill" :class="sc.visibility">{{ visibilityLabel(sc.visibility) }}</span>
                  <span class="kind-pill">
                    {{ sc.scheme_type === 'suite' ? `${sc.config_count} 组套件` : `${sc.rounds} 轮单组配置` }}
                  </span>
                  <span>参考 {{ sc.ref_cores }}核 · LLC {{ sc.ref_llc_kb }}KiB</span>
                  <span>作者: {{ sc.owner_name }}</span>
                </div>

                <p v-if="sc.description" class="sdd-desc">{{ sc.description }}</p>

                <ul v-if="sc.detail_lines?.length" class="sdd-lines">
                  <li v-for="(ln, li) in sc.detail_lines" :key="li">{{ ln }}</li>
                </ul>
                <div v-else class="sdd-sum">{{ sc.summary_line }}</div>

                <div class="sdd-actions">
                  <button
                    v-if="sc.scheme_type === 'single'"
                    type="button"
                    class="sc-act"
                    @click="handleEnqueueSuite(sc)"
                  >
                    + 加入批跑队列
                  </button>

                  <template v-if="sc.can_manage">
                    <button type="button" class="sc-act" @click="openShareOrEditModal(sc, true)">
                      分享/权限
                    </button>
                    <button
                      v-if="sc.visibility !== 'platform'"
                      type="button"
                      class="sc-act"
                      @click="handleQuickPublishPlatform(sc)"
                    >
                      发布至全平台
                    </button>
                    <button type="button" class="sc-act" @click="openShareOrEditModal(sc, false)">
                      编辑
                    </button>
                    <button type="button" class="sc-act danger" @click="handleDeleteScheme(sc)">
                      删除
                    </button>
                  </template>
                  <button v-else type="button" class="sc-act" @click="handleCloneScheme(sc)">
                    克隆副本
                  </button>
                </div>
              </div>
            </div>
          </div>
        </div>
      </div>
    </div>

    <!-- 保存自定义争用方案 & 定向分享 / 全平台发布弹窗 -->
    <div v-if="modalOpen" class="sm-mask" @click.self="modalOpen = false">
      <div class="sm-dialog">
        <div class="sm-head">
          <h3>
            {{
              modalMode === 'share_only'
                ? `分享与发布设置 — ${formName}`
                : modalMode === 'edit'
                  ? '编辑争用方案'
                  : formType === 'suite'
                    ? '保存多组争用测试套件'
                    : '保存自定义争用方案'
            }}
          </h3>
          <button type="button" class="sm-close" @click="modalOpen = false">✕</button>
        </div>

        <template v-if="modalMode !== 'share_only'">
          <div class="sm-field">
            <label>方案名称 *</label>
            <input
              v-model="formName"
              placeholder="如: 三核异构(LLC+行缓冲+TLB)并发"
            />
          </div>

          <div class="sm-row-2">
            <div class="sm-field">
              <label>分类标签（逗号分隔，选填）</label>
              <input v-model="formTags" placeholder="如: 异构三通道, 防饱和掩蔽" />
            </div>
            <div class="sm-field">
              <label>配置形态</label>
              <input
                :value="
                  formType === 'suite'
                    ? `多组测试套件 (${formPayload.configs?.length || 0} 组)`
                    : `单组逐核配置 (LLC ${formRefLlcKb}KiB · ${formRounds}轮)`
                "
                disabled
              />
            </div>
          </div>

          <div class="sm-field">
            <label>方案说明（选填，展开详情时展示）</label>
            <textarea
              v-model="formDesc"
              rows="2"
              placeholder="简要记录施压共享通道或适用场景..."
            ></textarea>
          </div>
        </template>

        <div class="sm-field">
          <label>保存与平台共享范围</label>
          <div class="vis-selector">
            <button
              type="button"
              class="vis-opt"
              :class="{ active: formVisibility === 'private' }"
              @click="formVisibility = 'private'"
            >
              <strong>仅自己保存（私有）</strong>
              <span>保存在个人方案库中</span>
            </button>

            <button
              type="button"
              class="vis-opt"
              :class="{ active: formVisibility === 'shared' }"
              @click="formVisibility = 'shared'"
            >
              <strong>定向分享给成员</strong>
              <span>勾选特定实验室队友可见</span>
            </button>

            <button
              type="button"
              class="vis-opt"
              :class="{ active: formVisibility === 'platform' }"
              @click="formVisibility = 'platform'"
            >
              <strong>发布到整个平台</strong>
              <span>所有登录成员均可直接复用</span>
            </button>
          </div>
        </div>

        <div v-if="formVisibility === 'shared'" class="peer-picker-box">
          <div class="pp-hd">
            <span>选择分享成员（已选 {{ formSharedUserIds.length }} 人）：</span>
          </div>
          <div v-if="availableTeammates.length === 0" class="pp-empty">
            暂无其他已注册成员，可直接选择「发布到整个平台」。
          </div>
          <div v-else class="pp-list">
            <label
              v-for="u in availableTeammates"
              :key="u.id"
              class="pp-item"
              :class="{ checked: formSharedUserIds.includes(u.id) }"
            >
              <input
                type="checkbox"
                :checked="formSharedUserIds.includes(u.id)"
                @change="toggleSharedUser(u.id)"
              />
              <strong>{{ u.display_name }}</strong>
              <small>@{{ u.username }}</small>
            </label>
          </div>
        </div>

        <p v-if="modalErr" class="sm-err">{{ modalErr }}</p>

        <div class="sm-foot">
          <button type="button" class="sd-btn" @click="modalOpen = false">取消</button>
          <button type="button" class="sd-btn primary" :disabled="saving" @click="submitModal">
            {{ saving ? '正在保存...' : '确认保存' }}
          </button>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.scheme-drawer {
  background: var(--rvs-bg-panel);
  border-bottom: 1px solid var(--rvs-border);
  border-top: 2px solid var(--rvs-accent);
  padding: 10px 16px 12px 16px;
}

.sd-toolbar {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
  padding-bottom: 8px;
  border-bottom: 1px solid var(--rvs-border);
  margin-bottom: 10px;
}

.sd-title-area {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}
.sd-title-area strong {
  font-size: 13.5px;
  color: var(--rvs-text-main);
}
.sd-hint {
  font-size: 11.5px;
  color: var(--rvs-text-muted);
}
.sd-hint kbd,
.sd-hint code {
  font-family: 'Consolas', monospace;
  font-size: 10.5px;
  padding: 0 5px;
  border-radius: 3px;
  background: var(--rvs-bg-sub);
  border: 1px solid var(--rvs-border-strong);
  color: var(--rvs-accent);
}

.sd-right {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
}
.sd-search {
  padding: 4px 9px;
  border: 1px solid var(--rvs-border-strong);
  border-radius: 4px;
  font-size: 12px;
  width: 170px;
  background: var(--rvs-bg-panel);
  color: var(--rvs-text-main);
}
.sd-btn {
  background: var(--rvs-bg-panel);
  border: 1px solid var(--rvs-border-strong);
  color: var(--rvs-text-main);
  padding: 4px 10px;
  border-radius: 4px;
  font-size: 12px;
  font-weight: 600;
  cursor: pointer;
}
.sd-btn:hover {
  border-color: var(--rvs-accent);
  color: var(--rvs-accent);
}
.sd-btn.primary {
  background: var(--rvs-accent);
  border-color: var(--rvs-accent);
  color: #ffffff;
}

.sd-err {
  background: var(--rvs-danger-bg);
  color: var(--rvs-danger);
  border: 1px solid var(--rvs-danger);
  padding: 6px 10px;
  border-radius: 4px;
  font-size: 12px;
  margin-bottom: 8px;
  display: flex;
  justify-content: space-between;
}

.sd-body {
  display: grid;
  grid-template-columns: 186px 1fr;
  gap: 14px;
  align-items: start;
}
@media (max-width: 760px) {
  .sd-body {
    grid-template-columns: 1fr;
  }
}

.sd-tree {
  background: var(--rvs-bg-sub);
  border: 1px solid var(--rvs-border);
  border-radius: 5px;
  padding: 8px;
  display: flex;
  flex-direction: column;
  gap: 3px;
}
.sdt-sec-lbl {
  font-size: 10.5px;
  font-weight: 700;
  color: var(--rvs-text-muted);
  padding: 2px 6px 4px 6px;
}
.sdt-sec-lbl.sub {
  margin-top: 6px;
  padding-top: 6px;
  border-top: 1px dashed var(--rvs-border);
}
.sdt-l1 {
  display: flex;
  justify-content: space-between;
  align-items: center;
  padding: 5px 8px;
  border: none;
  border-radius: 4px;
  background: transparent;
  color: var(--rvs-text-main);
  font-size: 12px;
  font-weight: 600;
  cursor: pointer;
  text-align: left;
}
.sdt-l1:hover {
  background: var(--rvs-bg-panel);
}
.sdt-l1.active {
  background: var(--rvs-accent);
  color: #ffffff;
}
.sdt-l1 small {
  font-family: 'Consolas', monospace;
  font-size: 11px;
  opacity: 0.85;
}
.sdt-l2-rail {
  margin-left: 8px;
  padding-left: 8px;
  border-left: 1.5px solid var(--rvs-border-strong);
  display: flex;
  flex-direction: column;
  gap: 2px;
}
.sdt-l2 {
  border: none;
  background: transparent;
  color: var(--rvs-text-muted);
  font-size: 11.5px;
  font-weight: 600;
  padding: 4px 7px;
  border-radius: 3px;
  text-align: left;
  cursor: pointer;
}
.sdt-l2:hover {
  color: var(--rvs-accent);
}
.sdt-l2.active {
  background: var(--rvs-accent-soft);
  color: var(--rvs-accent);
  font-weight: 700;
}

.sd-empty {
  padding: 18px;
  text-align: center;
  font-size: 12.5px;
  color: var(--rvs-text-muted);
  border: 1px dashed var(--rvs-border);
  border-radius: 5px;
}

/* 纯名称列表（双列紧凑排列，每项仅占一行名称） */
.sd-clean-list {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(300px, 1fr));
  gap: 7px;
  align-items: start;
}

.sc-row-card {
  border: 1px solid var(--rvs-border);
  border-radius: 5px;
  background: var(--rvs-bg-panel);
  transition: border-color 0.12s;
}
.sc-row-card:hover {
  border-color: var(--rvs-accent-bright);
}
.sc-row-card.selected {
  border-color: var(--rvs-accent);
  background: var(--rvs-accent-soft);
}
.sc-row-card.open {
  grid-column: 1 / -1;
  border-color: var(--rvs-accent);
}

.sc-name-bar {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 7px 10px;
  cursor: pointer;
}
.sc-dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: var(--rvs-accent);
  flex-shrink: 0;
}
.sc-dot.suite {
  background: var(--rvs-contention);
}
.sc-only-name {
  flex: 1;
  font-size: 13px;
  font-weight: 600;
  color: var(--rvs-text-main);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.sc-bar-right {
  display: flex;
  align-items: center;
  gap: 5px;
  flex-shrink: 0;
}
.sc-apply-link {
  border: 1px solid var(--rvs-accent-border);
  background: var(--rvs-accent-soft);
  color: var(--rvs-accent);
  font-size: 11.5px;
  font-weight: 700;
  padding: 2px 8px;
  border-radius: 3px;
  cursor: pointer;
}
.sc-apply-link:hover {
  background: var(--rvs-accent);
  color: #ffffff;
}
.sc-expand-btn {
  border: 1px solid transparent;
  background: transparent;
  color: var(--rvs-text-muted);
  font-size: 11.5px;
  font-weight: 600;
  padding: 2px 6px;
  border-radius: 3px;
  cursor: pointer;
}
.sc-expand-btn:hover {
  background: var(--rvs-bg-sub);
  color: var(--rvs-accent);
}

.sc-detail-drawer {
  border-top: 1px dashed var(--rvs-border);
  padding: 9px 12px 10px 12px;
  background: var(--rvs-bg-sub);
  display: flex;
  flex-direction: column;
  gap: 7px;
  font-size: 12px;
}
.sdd-meta {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
  font-size: 11.5px;
  color: var(--rvs-text-muted);
}
.vis-pill,
.kind-pill {
  padding: 1px 6px;
  border-radius: 3px;
  font-size: 11px;
  font-weight: 700;
  background: var(--rvs-bg-panel);
  border: 1px solid var(--rvs-border);
  color: var(--rvs-text-main);
}
.vis-pill.platform {
  background: var(--rvs-ok-bg);
  color: var(--rvs-ok);
  border-color: var(--rvs-ok);
}
.sdd-desc {
  color: var(--rvs-text-main);
  line-height: 1.45;
}
.sdd-lines {
  margin: 0;
  padding-left: 16px;
  font-family: 'Consolas', 'Microsoft YaHei', monospace;
  font-size: 11.5px;
  color: var(--rvs-text-muted);
  line-height: 1.5;
}
.sdd-sum {
  font-family: 'Consolas', monospace;
  font-size: 11.5px;
  color: var(--rvs-text-muted);
}
.sdd-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  padding-top: 4px;
}
.sc-act {
  background: var(--rvs-bg-panel);
  border: 1px solid var(--rvs-border-strong);
  color: var(--rvs-text-main);
  padding: 3px 9px;
  border-radius: 3px;
  font-size: 11.5px;
  font-weight: 600;
  cursor: pointer;
}
.sc-act:hover {
  border-color: var(--rvs-accent);
  color: var(--rvs-accent);
}
.sc-act.danger {
  color: var(--rvs-danger);
}

/* Modal 样式 */
.sm-mask {
  position: fixed;
  inset: 0;
  background: rgba(15, 23, 42, 0.45);
  z-index: 950;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 14px;
}
.sm-dialog {
  width: min(560px, 95vw);
  max-height: 88vh;
  overflow-y: auto;
  background: var(--rvs-bg-panel);
  border: 1px solid var(--rvs-border-strong);
  border-top: 3px solid var(--rvs-accent);
  border-radius: 6px;
  padding: 16px 18px;
  display: flex;
  flex-direction: column;
  gap: 11px;
}
.sm-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
}
.sm-head h3 {
  font-size: 15px;
  color: var(--rvs-text-main);
}
.sm-close {
  border: none;
  background: transparent;
  font-size: 16px;
  color: var(--rvs-text-muted);
  cursor: pointer;
}
.sm-field {
  display: flex;
  flex-direction: column;
  gap: 4px;
}
.sm-field label {
  font-size: 12px;
  font-weight: 700;
  color: var(--rvs-text-main);
}
.sm-field input,
.sm-field textarea {
  padding: 7px 9px;
  border: 1px solid var(--rvs-border-strong);
  border-radius: 4px;
  font-size: 12.5px;
  background: var(--rvs-bg-panel);
  color: var(--rvs-text-main);
}
.sm-row-2 {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 10px;
}
.vis-selector {
  display: grid;
  grid-template-columns: repeat(3, 1fr);
  gap: 7px;
}
.vis-opt {
  text-align: left;
  padding: 8px;
  border: 1px solid var(--rvs-border);
  border-radius: 4px;
  background: var(--rvs-bg-sub);
  cursor: pointer;
  display: flex;
  flex-direction: column;
  gap: 2px;
}
.vis-opt.active {
  border: 2px solid var(--rvs-accent);
  background: var(--rvs-accent-soft);
}
.vis-opt strong {
  font-size: 12px;
  color: var(--rvs-text-main);
}
.vis-opt span {
  font-size: 10.5px;
  color: var(--rvs-text-muted);
}
.peer-picker-box {
  background: var(--rvs-bg-sub);
  border: 1px solid var(--rvs-border);
  border-radius: 4px;
  padding: 8px 10px;
}
.pp-hd {
  font-size: 12px;
  margin-bottom: 6px;
}
.pp-empty {
  font-size: 11.5px;
  color: var(--rvs-text-muted);
}
.pp-list {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}
.pp-item {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  font-size: 12px;
  padding: 3px 8px;
  border-radius: 4px;
  background: var(--rvs-bg-panel);
  border: 1px solid var(--rvs-border);
}
.sm-err {
  color: var(--rvs-danger);
  font-size: 12px;
}
.sm-foot {
  display: flex;
  justify-content: flex-end;
  gap: 8px;
  padding-top: 6px;
}
</style>
