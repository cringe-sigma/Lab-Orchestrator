<script setup lang="ts">
import { ref, computed, onMounted } from 'vue'
import { useUserStore } from '../store'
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
const activeScope = ref<'all' | 'mine' | 'shared_to_me' | 'platform'>('all')
const keyword = ref('')
const counts = ref({ all: 0, mine: 0, shared_to_me: 0, platform: 0 })
const allSchemes = ref<ContentionSchemeItem[]>([])
const peers = ref<PeerUser[]>([])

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

const filteredSchemes = computed(() => {
  const kw = keyword.value.trim().toLowerCase()
  return allSchemes.value.filter((sc) => {
    if (activeScope.value === 'mine' && !sc.is_owner) return false
    if (
      activeScope.value === 'shared_to_me' &&
      (sc.is_owner || sc.visibility !== 'shared')
    ) {
      return false
    }
    if (activeScope.value === 'platform' && sc.visibility !== 'platform') return false
    if (!kw) return true
    const hay = [
      sc.name,
      sc.description,
      sc.owner_name,
      sc.owner_username,
      sc.summary_line,
      ...sc.tags,
    ]
      .join(' ')
      .toLowerCase()
    return hay.includes(kw)
  })
})

function visibilityLabel(vis: SchemeVisibility): string {
  if (vis === 'platform') return '全平台公开'
  if (vis === 'shared') return '定向分享'
  return '仅自己可见'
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
      emit(
        'toast',
        `已更新方案「${res.data.name}」共享状态为：${visibilityLabel(res.data.visibility)}`,
      )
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
      emit('toast', `已保存争用方案「${res.data.name}」（${visibilityLabel(res.data.visibility)}）`)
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
      emit(
        'toast',
        `已将方案「${res.data.name}」保存至平台（${visibilityLabel(res.data.visibility)}）`,
      )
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
    emit('toast', `已克隆为您的私有方案：「${res.data.name}」，可自由编辑或再次分享`)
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
})

defineExpose({
  openSaveDialog,
  refreshSchemes,
})
</script>

<template>
  <div>
    <!-- 按需展开的平台与个人争用方案库抽屉（默认折叠，零首屏干扰） -->
    <div v-if="expanded" class="scheme-drawer card">
      <div class="sd-toolbar">
        <div class="sd-scopes">
          <button
            type="button"
            :class="{ active: activeScope === 'all' }"
            @click="activeScope = 'all'"
          >
            全部可见 ({{ counts.all }})
          </button>
          <button
            type="button"
            :class="{ active: activeScope === 'platform' }"
            @click="activeScope = 'platform'"
          >
            全平台共享 ({{ counts.platform }})
          </button>
          <button
            type="button"
            :class="{ active: activeScope === 'shared_to_me' }"
            @click="activeScope = 'shared_to_me'"
          >
            队友分享给我 ({{ counts.shared_to_me }})
          </button>
          <button
            type="button"
            :class="{ active: activeScope === 'mine' }"
            @click="activeScope = 'mine'"
          >
            我的方案 ({{ counts.mine }})
          </button>
        </div>

        <div class="sd-right">
          <input
            v-model="keyword"
            class="sd-search"
            placeholder="搜索方案名 / 原语 / 标签 / 作者..."
          />
          <button type="button" class="sd-btn" @click="refreshSchemes">
            {{ loading ? '同步中...' : '刷新' }}
          </button>
          <button type="button" class="sd-btn primary" @click="emit('request-save-current')">
            + 保存当前配置为方案
          </button>
          <button type="button" class="sd-btn" @click="emit('update:expanded', false)">
            收起
          </button>
        </div>
      </div>

      <div v-if="errMsg" class="sd-err">
        <span>{{ errMsg }}</span>
        <button type="button" @click="errMsg = ''">✕</button>
      </div>

      <div v-if="filteredSchemes.length === 0" class="sd-empty">
        当前分类下暂无争用方案，可点击右上角「+ 保存当前配置为方案」创建并分享给队友或全平台。
      </div>

      <div v-else class="sd-grid">
        <div
          v-for="sc in filteredSchemes"
          :key="sc.id"
          class="sc-card rvs-tip-host"
          :class="sc.visibility"
        >
          <div class="sc-top">
            <span class="vis-pill" :class="sc.visibility">{{ visibilityLabel(sc.visibility) }}</span>
            <span class="kind-pill">
              {{ sc.scheme_type === 'suite' ? `${sc.config_count}组套件` : '单组配置' }}
            </span>
            <strong class="sc-name">{{ sc.name }}</strong>
            <span class="rvs-info-dot">逐核详情</span>
          </div>

          <div class="sc-meta-line">
            <span class="sc-sum">{{ sc.summary_line }}</span>
          </div>

          <div class="sc-foot">
            <span class="sc-author">
              作者: {{ sc.owner_name }}
              <template v-if="sc.visibility === 'shared' && sc.shared_users.length">
                · 共享给 {{ sc.shared_users.length }} 人
              </template>
              <template v-if="sc.use_count > 0"> · 复用 {{ sc.use_count }} 次</template>
            </span>

            <div class="sc-actions">
              <button
                v-if="sc.scheme_type === 'single'"
                type="button"
                class="sc-act primary"
                @click="handleApplyScheme(sc)"
              >
                载入实验台
              </button>
              <button
                type="button"
                class="sc-act"
                :class="{ primary: sc.scheme_type === 'suite' }"
                @click="handleEnqueueSuite(sc)"
              >
                {{ sc.scheme_type === 'suite' ? `导入批跑 (${sc.config_count})` : '+批跑' }}
              </button>

              <template v-if="sc.can_manage">
                <button
                  type="button"
                  class="sc-act"
                  title="修改共享对象或发布到全平台"
                  @click="openShareOrEditModal(sc, true)"
                >
                  分享/权限
                </button>
                <button
                  v-if="sc.visibility !== 'platform'"
                  type="button"
                  class="sc-act pub"
                  title="一键公开到全平台争用方案库"
                  @click="handleQuickPublishPlatform(sc)"
                >
                  发至全平台
                </button>
                <button
                  type="button"
                  class="sc-act"
                  title="修改方案名称、说明或标签"
                  @click="openShareOrEditModal(sc, false)"
                >
                  编辑
                </button>
                <button
                  type="button"
                  class="sc-act danger"
                  @click="handleDeleteScheme(sc)"
                >
                  删除
                </button>
              </template>
              <button
                v-else
                type="button"
                class="sc-act"
                title="复制一份到我的方案以便二次修改"
                @click="handleCloneScheme(sc)"
              >
                克隆副本
              </button>
            </div>
          </div>

          <!-- 鼠标悬停渐进披露浮层：完整逐核参数、说明、标签与共享对象 -->
          <div class="rvs-tip-pop" style="width: 340px">
            <strong>{{ sc.name }}（{{ visibilityLabel(sc.visibility) }}）</strong>
            <div v-if="sc.description" style="margin-bottom: 6px; color: #334155">
              {{ sc.description }}
            </div>
            <div
              v-for="(ln, li) in sc.detail_lines"
              :key="li"
              style="font-family: Consolas, monospace; font-size: 11px; color: #475569; line-height: 1.48"
            >
              • {{ ln }}
            </div>
            <div class="rvs-tip-row" style="margin-top: 6px; padding-top: 5px; border-top: 1px solid #e2e8f0">
              <span>参考环境</span>
              <span>{{ sc.ref_cores }}核 · LLC {{ sc.ref_llc_kb }}KiB · {{ sc.rounds }}轮</span>
            </div>
            <div v-if="sc.tags.length" class="rvs-tip-row">
              <span>标签</span>
              <span>{{ sc.tags.join(' / ') }}</span>
            </div>
            <div v-if="sc.visibility === 'shared'" class="rvs-tip-row">
              <span>定向分享给</span>
              <span>
                {{
                  sc.shared_users.length
                    ? sc.shared_users.map((u) => `${u.display_name}(@${u.username})`).join('、')
                    : '未指定'
                }}
              </span>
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
                  ? '编辑争用方案与共享范围'
                  : formType === 'suite'
                    ? '保存多组争用测试套件至平台'
                    : '保存自定义争用方案至平台'
            }}
          </h3>
          <button type="button" class="sm-close" @click="modalOpen = false">✕</button>
        </div>

        <template v-if="modalMode !== 'share_only'">
          <div class="sm-field">
            <label>方案名称 *</label>
            <input
              v-model="formName"
              placeholder="如: Cortex-A72 三核未饱和 Cache+Row+TLB 异构诊断方案"
            />
          </div>

          <div class="sm-row-2">
            <div class="sm-field">
              <label>分类标签（逗号分隔，选填）</label>
              <input v-model="formTags" placeholder="如: 异构三通道, 防饱和掩蔽, RPi4" />
            </div>
            <div class="sm-field">
              <label>配置形态</label>
              <input
                :value="
                  formType === 'suite'
                    ? `多组争用测试套件 (${formPayload.configs?.length || 0} 组配置)`
                    : `单组逐核争用方案 (参考 LLC ${formRefLlcKb}KiB · ${formRounds}轮)`
                "
                disabled
              />
            </div>
          </div>

          <div class="sm-field">
            <label>方案设计说明与适用场景（选填，将展示在悬停详情卡中）</label>
            <textarea
              v-model="formDesc"
              rows="2"
              placeholder="简要记录该方案施压的共享存储通道、参数设定依据或适用被测程序..."
            ></textarea>
          </div>
        </template>

        <!-- 三级保存与共享范围选择 -->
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
              <span>保存在我的个人方案库中，仅本人可见与随时复用</span>
            </button>

            <button
              type="button"
              class="vis-opt"
              :class="{ active: formVisibility === 'shared' }"
              @click="formVisibility = 'shared'"
            >
              <strong>定向分享给指定成员</strong>
              <span>勾选特定实验室队友，对方可在「分享给我」中一键载入或克隆</span>
            </button>

            <button
              type="button"
              class="vis-opt"
              :class="{ active: formVisibility === 'platform' }"
              @click="formVisibility = 'platform'"
            >
              <strong>发布到整个平台（全员公开）</strong>
              <span>上传至平台公共争用方案库，所有登录成员均可直接使用与复现</span>
            </button>
          </div>
        </div>

        <!-- 定向分享成员勾选区 -->
        <div v-if="formVisibility === 'shared'" class="peer-picker-box">
          <div class="pp-hd">
            <span>选择要分享的团队成员（已选 {{ formSharedUserIds.length }} 人）：</span>
            <button
              v-if="availableTeammates.length > 0"
              type="button"
              class="sd-btn"
              @click="
                formSharedUserIds =
                  formSharedUserIds.length === availableTeammates.length
                    ? []
                    : availableTeammates.map((u) => u.id)
              "
            >
              {{ formSharedUserIds.length === availableTeammates.length ? '清空选择' : '全选成员' }}
            </button>
          </div>

          <div v-if="availableTeammates.length === 0" class="pp-empty">
            当前平台除您之外暂无其他已注册成员。其他同学在登录页注册账号后即可在此勾选定向分享；或直接选择上方「发布到整个平台」。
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
            {{
              saving
                ? '正在保存...'
                : formVisibility === 'platform'
                  ? '保存并发布至全平台'
                  : formVisibility === 'shared'
                    ? '保存并分享给所选成员'
                    : '保存至我的方案库'
            }}
          </button>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.scheme-drawer {
  background: #f7f9fb;
  border: 1px solid #c5cfdc;
  border-top: 2px solid var(--rvs-accent);
  border-radius: 3px;
  padding: 12px 14px;
  margin-bottom: 12px;
}

.sd-toolbar {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
  padding-bottom: 10px;
  border-bottom: 1px solid #dfe5ee;
  margin-bottom: 10px;
}

.sd-scopes {
  display: flex;
  gap: 5px;
  flex-wrap: wrap;
}

.sd-scopes button {
  background: #ffffff;
  border: 1px solid #c4cdd9;
  color: #364152;
  padding: 4px 10px;
  border-radius: 2px;
  font-size: 12px;
  font-weight: 600;
  cursor: pointer;
}

.sd-scopes button:hover {
  border-color: var(--rvs-accent);
  background: #eef3f8;
}

.sd-scopes button.active {
  background: var(--rvs-accent);
  border-color: var(--rvs-accent);
  color: #ffffff;
}

.sd-right {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
}

.sd-search {
  padding: 4px 9px;
  border: 1px solid #c4cdd9;
  border-radius: 2px;
  font-size: 12px;
  min-width: 210px;
  background: #ffffff;
  color: #0f172a;
}

.sd-btn {
  background: #ffffff;
  border: 1px solid #bcc6d4;
  color: #1f2937;
  padding: 4px 10px;
  border-radius: 2px;
  font-size: 12px;
  font-weight: 600;
  cursor: pointer;
  white-space: nowrap;
}

.sd-btn:hover:not(:disabled) {
  background: #eef2f6;
  border-color: var(--rvs-accent);
}

.sd-btn.primary {
  background: var(--rvs-accent);
  border-color: var(--rvs-accent);
  color: #ffffff;
}

.sd-btn.primary:hover:not(:disabled) {
  background: #1e3a5f;
}

.sd-err {
  background: #fef2f2;
  border: 1px solid #fca5a5;
  color: #991b1b;
  padding: 6px 10px;
  border-radius: 2px;
  font-size: 12px;
  margin-bottom: 8px;
  display: flex;
  justify-content: space-between;
}

.sd-err button {
  background: none;
  border: none;
  color: inherit;
  cursor: pointer;
}

.sd-empty {
  padding: 18px 12px;
  text-align: center;
  font-size: 12.5px;
  color: #64748b;
  background: #ffffff;
  border: 1px dashed #cbd5e1;
  border-radius: 2px;
}

.sd-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 9px;
  overflow: visible;
}

@media (max-width: 1100px) {
  .sd-grid {
    grid-template-columns: 1fr;
  }
}

.sc-card {
  min-width: 0;
  background: #ffffff;
  border: 1px solid #cfd7e3;
  border-left: 3px solid #64748b;
  border-radius: 2px;
  padding: 9px 11px;
  display: flex;
  flex-direction: column;
  gap: 5px;
  overflow: visible;
}

.sc-card.platform {
  border-left-color: var(--rvs-accent);
}

.sc-card.shared {
  border-left-color: #876240;
}

.sc-top {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
}

.vis-pill {
  font-size: 10.5px;
  font-weight: 700;
  padding: 1px 6px;
  border-radius: 2px;
  background: #e8ecf2;
  color: #475569;
}

.vis-pill.platform {
  background: #e6eef8;
  color: var(--rvs-accent);
  border: 1px solid #bfd0e6;
}

.vis-pill.shared {
  background: #f5efe6;
  color: #7c5832;
  border: 1px solid #decbb2;
}

.kind-pill {
  font-family: 'Consolas', 'Microsoft YaHei', sans-serif;
  font-size: 10.5px;
  font-weight: 600;
  padding: 1px 5px;
  border-radius: 2px;
  background: #f1f5f9;
  border: 1px solid #d5dde7;
  color: #334155;
}

.sc-name {
  font-size: 13px;
  color: #0f172a;
  flex: 1;
  min-width: 140px;
}

.sc-meta-line {
  font-family: 'Consolas', 'Microsoft YaHei', sans-serif;
  font-size: 11px;
  color: #526071;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.sc-foot {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  padding-top: 4px;
  border-top: 1px solid #eef2f6;
}

.sc-author {
  font-size: 11px;
  color: #64748b;
}

.sc-actions {
  display: flex;
  gap: 4px;
  flex-wrap: wrap;
}

.sc-act {
  background: #f8fafc;
  border: 1px solid #cbd5e1;
  color: #1e293b;
  padding: 2px 8px;
  border-radius: 2px;
  font-size: 11px;
  font-weight: 600;
  cursor: pointer;
}

.sc-act:hover {
  background: #e8eef5;
  border-color: var(--rvs-accent);
}

.sc-act.primary {
  background: var(--rvs-accent);
  border-color: var(--rvs-accent);
  color: #ffffff;
}

.sc-act.pub {
  background: #ebf3f1;
  border-color: #b7d1cb;
  color: #2d5e56;
}

.sc-act.danger {
  color: #991b1b;
  border-color: #f3c2c2;
  background: #fff8f8;
}

/* 保存与分享弹窗 */
.sm-mask {
  position: fixed;
  inset: 0;
  background: rgba(15, 23, 42, 0.45);
  display: flex;
  align-items: center;
  justify-content: center;
  z-index: 1200;
}

.sm-dialog {
  background: #ffffff;
  border: 1px solid #94a3b8;
  border-top: 3px solid var(--rvs-accent);
  border-radius: 3px;
  width: 620px;
  max-width: 94vw;
  max-height: 88vh;
  overflow-y: auto;
  padding: 16px 18px;
  display: flex;
  flex-direction: column;
  gap: 11px;
}

.sm-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  padding-bottom: 8px;
  border-bottom: 1px solid #e2e8f0;
}

.sm-head h3 {
  font-size: 14.5px;
  color: #0f172a;
  margin: 0;
}

.sm-close {
  background: none;
  border: none;
  font-size: 16px;
  color: #64748b;
  cursor: pointer;
}

.sm-row-2 {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 10px;
}

.sm-field {
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.sm-field label {
  font-size: 12px;
  font-weight: 700;
  color: #334155;
}

.sm-field input,
.sm-field textarea {
  padding: 6px 9px;
  border: 1px solid #cbd5e1;
  border-radius: 2px;
  font-size: 12.5px;
  color: #0f172a;
  font-family: inherit;
}

.sm-field input:disabled {
  background: #f1f5f9;
  color: #64748b;
}

.vis-selector {
  display: grid;
  grid-template-columns: repeat(3, 1fr);
  gap: 8px;
}

@media (max-width: 640px) {
  .sm-row-2,
  .vis-selector {
    grid-template-columns: 1fr;
  }
}

.vis-opt {
  background: #f8fafc;
  border: 1px solid #cbd5e1;
  border-radius: 2px;
  padding: 8px 10px;
  text-align: left;
  cursor: pointer;
  display: flex;
  flex-direction: column;
  gap: 3px;
}

.vis-opt strong {
  font-size: 12px;
  color: #0f172a;
}

.vis-opt span {
  font-size: 11px;
  color: #64748b;
  line-height: 1.4;
}

.vis-opt.active {
  background: #eaeff6;
  border-color: var(--rvs-accent);
  border-top: 2px solid var(--rvs-accent);
}

.peer-picker-box {
  background: #f8fafc;
  border: 1px solid #cfd7e3;
  border-radius: 2px;
  padding: 9px 11px;
  display: flex;
  flex-direction: column;
  gap: 7px;
}

.pp-hd {
  display: flex;
  justify-content: space-between;
  align-items: center;
  font-size: 12px;
  font-weight: 700;
  color: #334155;
}

.pp-empty {
  font-size: 11.5px;
  color: #64748b;
  line-height: 1.45;
}

.pp-list {
  display: flex;
  gap: 7px;
  flex-wrap: wrap;
}

.pp-item {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  background: #ffffff;
  border: 1px solid #cbd5e1;
  padding: 4px 9px;
  border-radius: 2px;
  font-size: 12px;
  cursor: pointer;
}

.pp-item.checked {
  background: #eaeff6;
  border-color: var(--rvs-accent);
}

.pp-item small {
  color: #64748b;
  font-family: 'Consolas', monospace;
}

.sm-err {
  color: #991b1b;
  background: #fef2f2;
  border: 1px solid #fca5a5;
  padding: 6px 9px;
  border-radius: 2px;
  font-size: 12px;
  margin: 0;
}

.sm-foot {
  display: flex;
  justify-content: flex-end;
  gap: 8px;
  padding-top: 6px;
  border-top: 1px solid #e2e8f0;
}
</style>
