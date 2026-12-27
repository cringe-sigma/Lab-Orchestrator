<script setup lang="ts">
import { ref, computed, nextTick, onMounted, onUnmounted } from 'vue'
import {
  boardApi,
  bookingApi,
  type BoardData,
  type BoardPowerConfig,
  type BoardPowerPresetItem,
  type LanDeviceCandidate,
  type LocalSerialCandidate,
  type LocalBoardDiscoveryResult,
} from '../api/client'
import { useUserStore } from '../store'
import SshOneClickSetupModal, { type SshSetupPrefill } from '../components/SshOneClickSetupModal.vue'

const userStore = useUserStore()
const boards = ref<BoardData[]>([])
const loading = ref(true)
const syncingSsh = ref(false)
const probingId = ref<number | null>(null)
const syncBanner = ref('')
const apiErrorBanner = ref('')

// 手动添加与折叠高级选项
const showAddForm = ref(false)
const showAdvancedConn = ref(false)
const addError = ref('')

// 零命令行一键配置 SSH 免密与连接弹窗
const showSshOneClickModal = ref(false)
const sshOneClickPrefill = ref<SshSetupPrefill | null>(null)

// 一键为开发板安装原生 GCC 弹窗（支持离线网线直连板卡通过 SSH 隧道代理下载）
const installGccTarget = ref<BoardData | null>(null)
const installGccSudoPass = ref('')
const installGccRunning = ref(false)
const installGccMsg = ref<{ ok: boolean; text: string; log?: string } | null>(null)

function openInstallGccModal(board: BoardData) {
  installGccTarget.value = board
  installGccSudoPass.value = ''
  installGccMsg.value = null
}

async function submitInstallBoardGcc() {
  if (!installGccTarget.value) return
  installGccRunning.value = true
  installGccMsg.value = null
  try {
    const { data } = await boardApi.installGcc(installGccTarget.value.id, installGccSudoPass.value)
    if (data.board) {
      replaceBoard(data.board)
      installGccTarget.value = data.board
    }
    installGccMsg.value = {
      ok: data.ok,
      text: data.message,
      log: data.log,
    }
    if (data.ok) {
      syncBanner.value = data.message
    }
  } catch (err: any) {
    installGccMsg.value = {
      ok: false,
      text: err?.response?.data?.detail || err?.message || '安装板端 GCC 失败',
    }
  } finally {
    installGccRunning.value = false
  }
}

function openSshOneClickSetup(prefill?: SshSetupPrefill | null) {
  sshOneClickPrefill.value = prefill || null
  showSshOneClickModal.value = true
}

function handleSshBootstrapBoardReady(board: BoardData) {
  replaceBoard(board)
  for (const d of lanCandidates.value) {
    if (d.ip === board.host && (d.port || 22) === (board.port || 22)) {
      d.already_managed = true
    }
  }
  syncBanner.value = `已完成开发板「${board.name}」(${board.username}@${board.host}) 的一键 SSH 配置与拓扑探测`
}

// 本机全通道开发板自动搜索弹窗 (SSH Config + 直连网段/mDNS/本机映射端口 + USB 串口)
const showScanModal = ref(false)
const scanningLan = ref(false)
const scanTab = ref<'ssh' | 'serial'>('ssh')
const showSystemSerialPorts = ref(false)
const expandedScanKeys = ref<Record<string, boolean>>({})
const discoverySummary = ref<LocalBoardDiscoveryResult['summary'] | null>(null)
const discoverySyncStats = ref<{ added: number; updated: number; total_config_hosts: number } | null>(null)
const lanCandidates = ref<LanDeviceCandidate[]>([])
const serialCandidates = ref<LocalSerialCandidate[]>([])
const adoptUserMap = ref<Record<string, string>>({})
const adoptPassMap = ref<Record<string, string>>({})
const adoptNameMap = ref<Record<string, string>>({})
const adoptSerialNameMap = ref<Record<string, string>>({})
const adoptSerialBaudMap = ref<Record<string, number>>({})
const adoptingIp = ref<string | null>(null)
const adoptingSerialPort = ref<string | null>(null)

const usbSerialBoards = computed(() =>
  serialCandidates.value.filter((p) => p.category === 'usb_board'),
)
const systemOrBtSerialPorts = computed(() =>
  serialCandidates.value.filter((p) => p.category !== 'usb_board'),
)

function toggleScanDetail(key: string) {
  expandedScanKeys.value = {
    ...expandedScanKeys.value,
    [key]: !expandedScanKeys.value[key],
  }
}

// 删除确认弹窗
const deleteTarget = ref<BoardData | null>(null)
const deletePassword = ref('')
const deleteError = ref('')

// 编辑板卡弹窗
const editTarget = ref<BoardData | null>(null)
const editForm = ref({
  name: '',
  board_type: 'linux',
  conn_type: 'ssh',
  host: '',
  port: 22,
  username: '',
  ssh_password: '',
  clear_ssh_password: false,
  auto_maintain: true,
  use_jump: false,
  jump_host: '',
  jump_port: 22,
  jump_username: '',
  jump_password: '',
  clear_jump_password: false,
  serial_port: '',
  serial_baud: 115200,
  tags: '',
  description: '',
})
const editSaving = ref(false)
const editError = ref('')

const serverUrl = window.location.origin
const activeBookings = ref<Set<number>>(new Set())

// 前端实时轮询定时器
const liveRefresh = ref(true)
let pollTimer: ReturnType<typeof setInterval> | null = null

function createEmptyForm() {
  return {
    name: '',
    board_type: 'linux',
    conn_type: 'ssh',
    host: '',
    port: 22,
    username: '',
    ssh_password: '',
    use_jump: false,
    jump_host: '',
    jump_port: 22,
    jump_username: '',
    jump_password: '',
    serial_port: '',
    serial_baud: 115200,
    tags: '',
    description: '',
  }
}

const form = ref(createEmptyForm())

// 快捷指令面板（一键常用巡检/维护按钮 + 自定义快捷按键 + 滚动定位到新发送命令起始处）
interface QuickExecEntry {
  id: number
  ts: string
  label?: string
  cmd: string
  status: 'running' | 'ok' | 'err'
  output: string
  durationMs?: number
}

interface QuickPresetBtn {
  key: string
  label: string
  cmd: string
  tip: string
  group: 'inspect' | 'rt_maint' | 'custom'
}

const BUILTIN_SSH_QUICK_BTNS: QuickPresetBtn[] = [
  {
    key: 'ls_home',
    label: '主目录文件 (ls)',
    cmd: 'ls -lh',
    tip: '查看开发板当前用户主目录文件列表 (ls -lh)',
    group: 'inspect',
  },
  {
    key: 'ls_shm',
    label: '内存盘 (/dev/shm)',
    cmd: 'df -h /dev/shm && ls -lh /dev/shm',
    tip: '查看实验内存盘 /dev/shm 剩余容量与驻留测程文件',
    group: 'inspect',
  },
  {
    key: 'temp_freq',
    label: '温度与主频',
    cmd: 'echo "温度: $(awk \'{printf "%.1f°C", $1/1000}\' /sys/class/thermal/thermal_zone0/temp 2>/dev/null || echo N/A)  |  调频器: $(cat /sys/devices/system/cpu/cpu0/cpufreq/scaling_governor 2>/dev/null || echo N/A)  |  当前主频: $(awk \'{printf "%.0f MHz", $1/1000}\' /sys/devices/system/cpu/cpu0/cpufreq/scaling_cur_freq 2>/dev/null || echo N/A)"',
    tip: '即时读取 SoC 核心温度、CPUFreq 调频策略与实时运行主频',
    group: 'inspect',
  },
  {
    key: 'top_ps',
    label: '占核进程排查',
    cmd: 'ps -eo pid,psr,pcpu,pmem,comm --sort=-pcpu | head -n 12',
    tip: '按 CPU 占用率列出前 11 个进程及其绑定的物理核号 (PSR)，排查背景噪声',
    group: 'inspect',
  },
  {
    key: 'mem_disk',
    label: '内存与存储',
    cmd: 'free -m && df -h /',
    tip: '查看物理内存可用量与根分区磁盘空间',
    group: 'inspect',
  },
  {
    key: 'lscpu_cache',
    label: '多核与缓存架构',
    cmd: 'lscpu | grep -E "Architecture|Model name|CPU\\(s\\)|Core|MHz|L1d|L1i|L2|L3"',
    tip: '读取处理器微架构、物理核数与各级 Cache 容量信息',
    group: 'rt_maint',
  },
  {
    key: 'pmu_check',
    label: 'PMU 计数器自检',
    cmd: 'perf stat -e cycles,instructions true 2>&1 | head -n 12',
    tip: '检测板端 Linux perf 硬件性能计数器权限与可用状态',
    group: 'rt_maint',
  },
  {
    key: 'lock_perf',
    label: '切至定频模式',
    cmd: 'for g in /sys/devices/system/cpu/cpu*/cpufreq/scaling_governor; do echo performance | sudo -n tee "$g" >/dev/null 2>&1; done; head -n 1 /sys/devices/system/cpu/cpu*/cpufreq/scaling_governor',
    tip: '尝试将所有 CPU 核心调频器锁定为 performance 定频模式并回显结果',
    group: 'rt_maint',
  },
  {
    key: 'clean_shm',
    label: '清理残留测程',
    cmd: 'pkill -f "/dev/shm/muco_" 2>/dev/null; rm -vf /dev/shm/muco_* 2>/dev/null; echo "已清理 /dev/shm 临时测程，当前剩余空间:"; df -h /dev/shm',
    tip: '终止可能残留的测程进程并清理 /dev/shm 下的临时编译产物',
    group: 'rt_maint',
  },
]

const BUILTIN_SERIAL_QUICK_BTNS: QuickPresetBtn[] = [
  { key: 'ser_help', label: 'help', cmd: 'help', tip: '发送 help 查看串口固件支持指令', group: 'inspect' },
  { key: 'ser_ver', label: 'version', cmd: 'version', tip: '查询板端固件版本', group: 'inspect' },
  { key: 'ser_stat', label: 'status', cmd: 'status', tip: '查询 MCU 运行状态', group: 'inspect' },
  { key: 'ser_at', label: 'AT 探活', cmd: 'AT', tip: '发送 AT 测试指令', group: 'inspect' },
]

const CUSTOM_QUICK_BTNS_KEY = 'lo_board_custom_quick_btns_v1'
function loadSavedCustomQuickBtns(): QuickPresetBtn[] {
  try {
    const raw = localStorage.getItem(CUSTOM_QUICK_BTNS_KEY)
    if (!raw) return []
    const parsed = JSON.parse(raw)
    return Array.isArray(parsed) ? parsed : []
  } catch {
    return []
  }
}

const customQuickBtns = ref<QuickPresetBtn[]>(loadSavedCustomQuickBtns())
const showAddQuickBtnForm = ref(false)
const showManualCmdInput = ref(false)
const newQuickLabel = ref('')
const newQuickCmd = ref('')

function addCustomQuickBtn() {
  const lbl = newQuickLabel.value.trim()
  const cmd = newQuickCmd.value.trim()
  if (!lbl || !cmd) return
  customQuickBtns.value.push({
    key: `cust_${Date.now()}`,
    label: lbl,
    cmd,
    tip: `自定义快捷命令: ${cmd}`,
    group: 'custom',
  })
  try {
    localStorage.setItem(CUSTOM_QUICK_BTNS_KEY, JSON.stringify(customQuickBtns.value))
  } catch {}
  newQuickLabel.value = ''
  newQuickCmd.value = ''
  showAddQuickBtnForm.value = false
}

function removeCustomQuickBtn(key: string) {
  customQuickBtns.value = customQuickBtns.value.filter((b) => b.key !== key)
  try {
    localStorage.setItem(CUSTOM_QUICK_BTNS_KEY, JSON.stringify(customQuickBtns.value))
  } catch {}
}

const execBoardId = ref<number | null>(null)
const execCommand = ref('')
const execRunningId = ref<number | null>(null)
const latestExecEntryId = ref<number>(0)
const execEntriesByBoard = ref<Record<number, QuickExecEntry[]>>({})
const execCmdHistory = ref<string[]>([])
const execHistoryCursor = ref<number>(-1)
const termOutputRefs = new Map<number, HTMLElement>()
const termEntryRefs = new Map<string, HTMLElement>()
const execPanelRefs = new Map<number, HTMLElement>()
const termInputRefs = new Map<number, HTMLInputElement>()
let execSeq = 1

function setTermOutputRef(boardId: number, el: unknown) {
  if (el instanceof HTMLElement) termOutputRefs.set(boardId, el)
  else termOutputRefs.delete(boardId)
}

function setTermEntryRef(boardId: number, entryId: number, el: unknown) {
  const k = `${boardId}:${entryId}`
  if (el instanceof HTMLElement) termEntryRefs.set(k, el)
  else termEntryRefs.delete(k)
}

function setExecPanelRef(boardId: number, el: unknown) {
  if (el instanceof HTMLElement) execPanelRefs.set(boardId, el)
  else execPanelRefs.delete(boardId)
}

function setTermInputRef(boardId: number, el: unknown) {
  if (el instanceof HTMLInputElement) termInputRefs.set(boardId, el)
  else termInputRefs.delete(boardId)
}

function getBoardExecEntries(boardId: number): QuickExecEntry[] {
  return execEntriesByBoard.value[boardId] || []
}

function clearBoardExecEntries(boardId: number) {
  execEntriesByBoard.value = {
    ...execEntriesByBoard.value,
    [boardId]: [],
  }
}

/**
 * 将输出滚动条精准对齐到「新发送命令块」的顶部起始处（而非输出末尾底部），
 * 确保像 ls / lscpu 这类多行及时返回结果能直接从命令标题与第 1 行开始往下阅读。
 */
async function scrollExecToNewCommandStart(boardId: number, entryId?: number, focusInput = false) {
  await nextTick()
  const alignNow = () => {
    const outEl = termOutputRefs.get(boardId)
    const targetEntryId = entryId ?? latestExecEntryId.value
    const entryEl = targetEntryId ? termEntryRefs.get(`${boardId}:${targetEntryId}`) : null
    if (outEl && entryEl) {
      const outRect = outEl.getBoundingClientRect()
      const entryRect = entryEl.getBoundingClientRect()
      const desiredTop = outEl.scrollTop + (entryRect.top - outRect.top) - 6
      outEl.scrollTop = Math.max(0, desiredTop)
    }
    const panelEl = execPanelRefs.get(boardId)
    if (panelEl) {
      panelEl.scrollIntoView({ behavior: 'smooth', block: 'nearest' })
    }
    if (focusInput && showManualCmdInput.value) {
      const inpEl = termInputRefs.get(boardId)
      inpEl?.focus({ preventScroll: true })
    }
  }
  alignNow()
  if (typeof requestAnimationFrame === 'function') {
    requestAnimationFrame(() => alignNow())
  }
}

async function toggleQuickExecPanel(boardId: number) {
  if (execBoardId.value === boardId) {
    execBoardId.value = null
    return
  }
  execBoardId.value = boardId
  execHistoryCursor.value = -1
  const entries = getBoardExecEntries(boardId)
  const lastId = entries.length ? entries[entries.length - 1].id : undefined
  await scrollExecToNewCommandStart(boardId, lastId, false)
}

function onExecInputKeydown(ev: KeyboardEvent, boardId: number) {
  if (ev.key === 'Enter') {
    ev.preventDefault()
    execOnBoard(boardId)
  } else if (ev.key === 'ArrowUp') {
    ev.preventDefault()
    if (!execCmdHistory.value.length) return
    if (execHistoryCursor.value < 0) {
      execHistoryCursor.value = execCmdHistory.value.length - 1
    } else if (execHistoryCursor.value > 0) {
      execHistoryCursor.value--
    }
    execCommand.value = execCmdHistory.value[execHistoryCursor.value] || ''
  } else if (ev.key === 'ArrowDown') {
    ev.preventDefault()
    if (execHistoryCursor.value < 0) return
    if (execHistoryCursor.value < execCmdHistory.value.length - 1) {
      execHistoryCursor.value++
      execCommand.value = execCmdHistory.value[execHistoryCursor.value] || ''
    } else {
      execHistoryCursor.value = -1
      execCommand.value = ''
    }
  }
}

// 后台自动感知到的未纳管新设备
const autoDetectedSsh = ref<LanDeviceCandidate[]>([])
const autoDetectedSerial = ref<LocalSerialCandidate[]>([])
const totalAutoDetectedNew = computed(
  () => autoDetectedSsh.value.length + autoDetectedSerial.value.length,
)

// 顶部态势统计指标
const stats = computed(() => {
  const total = boards.value.length
  const sshAuto = boards.value.filter((b) => b.discovery_source === 'ssh_config').length
  const online = boards.value.filter((b) => b.status === 'online' || b.status === 'busy').length
  const perfReady = boards.value.filter(
    (b) => (b.status === 'online' || b.status === 'busy') && b.hw_info?.governor === 'performance',
  ).length
  const locked = boards.value.filter((b) => !!b.locked_by).length
  return { total, sshAuto, online, perfReady, locked }
})

async function loadData(silent = false) {
  if (!silent) loading.value = true
  try {
    const bRes = await boardApi.list()
    boards.value = bRes.data
    apiErrorBanner.value = ''
  } catch (err: any) {
    const reason = err.response?.data?.detail || err.message || '后端服务不可达'
    apiErrorBanner.value = `后端 API 请求失败：${reason}（已自动暂停前端轮询，不重复重试）`
    liveRefresh.value = false
    return
  } finally {
    if (!silent) loading.value = false
  }
  try {
    const adRes = await boardApi.autoDetected()
    autoDetectedSsh.value = adRes.data.unmanaged_ssh || []
    autoDetectedSerial.value = adRes.data.unmanaged_usb_serial || []
  } catch {}
  try {
    const bkRes = await bookingApi.list()
    const set = new Set<number>()
    bkRes.data
      .filter((bk) => bk.status === 'active')
      .forEach((bk) => set.add(bk.board_id))
    activeBookings.value = set
  } catch {}
}

async function retryBackendConnection() {
  apiErrorBanner.value = ''
  await loadData(false)
  if (!apiErrorBanner.value) {
    liveRefresh.value = true
  }
}

onMounted(async () => {
  await loadData(false)
  pollTimer = setInterval(() => {
    if (liveRefresh.value && !syncingSsh.value) {
      loadData(true)
    }
  }, 10000)
})

onUnmounted(() => {
  if (pollTimer) clearInterval(pollTimer)
})

function isLockedByOther(board: BoardData): boolean {
  return !!board.locked_by && board.locked_by !== userStore.userInfo?.id
}

function isLockedByMe(board: BoardData): boolean {
  return !!board.locked_by && board.locked_by === userStore.userInfo?.id
}

function replaceBoard(updated: BoardData) {
  const idx = boards.value.findIndex((b) => b.id === updated.id)
  if (idx !== -1) boards.value[idx] = updated
  else boards.value.push(updated)
}

async function handleSyncSsh() {
  syncingSsh.value = true
  syncBanner.value = ''
  try {
    const res = await boardApi.syncSsh(true)
    boards.value = res.data.boards
    const s = res.data.sync
    syncBanner.value = `已完成 ~/.ssh/config 同步与遥测刷新：识别配置主机 ${s.total_config_hosts} 台（新增 ${s.added} 台，更新 ${s.updated} 台）`
    setTimeout(() => {
      syncBanner.value = ''
    }, 6000)
  } catch (err: any) {
    alert(err.response?.data?.detail || '同步 SSH 配置失败')
  } finally {
    syncingSsh.value = false
  }
}

async function openLanScanner() {
  showScanModal.value = true
  scanningLan.value = true
  expandedScanKeys.value = {}
  lanCandidates.value = []
  serialCandidates.value = []
  try {
    const res = await boardApi.discoverLocal(true, true)
    boards.value = res.data.boards
    discoverySyncStats.value = res.data.sync
    discoverySummary.value = res.data.summary
    lanCandidates.value = res.data.ssh_devices || []
    serialCandidates.value = res.data.serial_ports || []

    for (const d of lanCandidates.value) {
      const endpointKey = `${d.ip}:${d.port}`
      adoptUserMap.value[endpointKey] = d.suggested_user || 'pi'
      adoptPassMap.value[endpointKey] = ''
      adoptNameMap.value[endpointKey] = d.hostname
        ? d.hostname.replace('.local', '')
        : d.vendor.includes('Raspberry')
          ? `RPi-${d.ip.split('.').pop()}`
          : d.port !== 22
            ? `LocalBoard-${d.port}`
            : `SSH-Board-${d.ip.split('.').pop()}`
    }
    for (const sp of serialCandidates.value) {
      adoptSerialNameMap.value[sp.device] = sp.suggested_name
      adoptSerialBaudMap.value[sp.device] = sp.suggested_baud || 115200
    }

    // 若未发现新网口设备但发现了 USB 串口开发板，自动切到 USB 串口页签
    if (lanCandidates.value.length === 0 && usbSerialBoards.value.length > 0) {
      scanTab.value = 'serial'
    } else {
      scanTab.value = 'ssh'
    }
  } catch (err: any) {
    apiErrorBanner.value = err.response?.data?.detail || '自动搜索本机开发板失败'
  } finally {
    scanningLan.value = false
  }
}

async function handleAdoptDevice(dev: LanDeviceCandidate) {
  const endpointKey = `${dev.ip}:${dev.port}`
  const pw = adoptPassMap.value[endpointKey] || ''
  const uname = adoptUserMap.value[endpointKey] || dev.suggested_user || 'pi'
  const bname = adoptNameMap.value[endpointKey] || ''
  adoptingIp.value = endpointKey
  try {
    // 若用户填写了初始密码或尚未配置免密密钥，直接走一键配置免密公钥 + ~/.ssh/config + 纳管全流程
    if (pw || !dev.has_local_key) {
      const bootRes = await boardApi.sshBootstrap({
        name: bname,
        host: dev.ip,
        port: dev.port,
        username: uname,
        ssh_password: pw,
        install_pubkey: true,
        write_ssh_config: true,
        clear_password_after_key: true,
      })
      replaceBoard(bootRes.data.board)
      dev.already_managed = true
      dev.has_local_key = bootRes.data.passwordless_verified || dev.has_local_key
      syncBanner.value = bootRes.data.passwordless_verified
        ? `已自动为 ${dev.ip} 部署免密 SSH 公钥、写入 ~/.ssh/config 并完成纳管！`
        : `已完成 ${dev.ip} 的 SSH 连接与纳管`
    } else {
      const res = await boardApi.adoptLan({
        ip: dev.ip,
        port: dev.port,
        username: uname,
        ssh_password: pw,
        name: bname,
      })
      replaceBoard(res.data)
      dev.already_managed = true
    }
  } catch (err: any) {
    alert(err.response?.data?.detail || '一键配置/纳管 SSH 设备失败（请核对初始用户名和密码）')
  } finally {
    adoptingIp.value = null
  }
}

async function handleAdoptSerialDevice(sp: LocalSerialCandidate) {
  adoptingSerialPort.value = sp.device
  try {
    const res = await boardApi.adoptSerial({
      serial_port: sp.device,
      serial_baud: adoptSerialBaudMap.value[sp.device] || 115200,
      board_type: 'mcu',
      name: adoptSerialNameMap.value[sp.device] || sp.suggested_name,
      description: `${sp.chip_vendor} · ${sp.description}${sp.vid_pid ? ' (' + sp.vid_pid + ')' : ''}`,
    })
    replaceBoard(res.data)
    sp.already_managed = true
  } catch (err: any) {
    alert(err.response?.data?.detail || '纳管串口开发板失败（需要添加板子权限）')
  } finally {
    adoptingSerialPort.value = null
  }
}

async function checkSingleBoard(id: number) {
  probingId.value = id
  apiErrorBanner.value = ''
  try {
    const res = await boardApi.check(id)
    replaceBoard(res.data)
    if (res.data.status === 'offline' || res.data.hw_info?.last_error) {
      const reason = res.data.hw_info?.last_error || '目标设备无响应'
      apiErrorBanner.value = `板卡 "${res.data.name}" (#${res.data.id}) 探测失败：${reason}（已熔断暂停后台重试）`
    } else {
      syncBanner.value = `板卡 "${res.data.name}" (#${res.data.id}) 探测连通正常，硬件遥测已刷新`
      setTimeout(() => {
        syncBanner.value = ''
      }, 4000)
    }
  } catch (err: any) {
    apiErrorBanner.value = `探测请求失败：${err.response?.data?.detail || err.message}`
  } finally {
    probingId.value = null
  }
}

async function handleToggleMaintain(board: BoardData) {
  try {
    const res = await boardApi.toggleAutoMaintain(board.id, !board.auto_maintain)
    replaceBoard(res.data)
  } catch (err: any) {
    alert(err.response?.data?.detail || '修改自动巡检状态失败')
  }
}

async function addBoard() {
  addError.value = ''
  if (!form.value.name.trim()) {
    addError.value = '请填写板子名称'
    return
  }
  try {
    const payload = {
      ...form.value,
      board_type: form.value.conn_type === 'serial' ? 'mcu' : form.value.board_type,
      jump_host: form.value.use_jump ? form.value.jump_host : '',
      jump_username: form.value.use_jump ? form.value.jump_username : '',
      jump_password: form.value.use_jump ? form.value.jump_password : '',
    }
    const res = await boardApi.create(payload)
    replaceBoard(res.data)
    showAddForm.value = false
    showAdvancedConn.value = false
    form.value = createEmptyForm()
  } catch (err: any) {
    addError.value = err.response?.data?.detail || '添加板子失败'
  }
}

async function handleLock(board: BoardData) {
  try {
    const res = await boardApi.lock(board.id)
    replaceBoard(res.data)
  } catch (err: any) {
    alert(err.response?.data?.detail || '加锁失败')
  }
}

async function handleUnlock(board: BoardData, force = false) {
  if (force) {
    const ok = confirm(
      `强制解锁确认：\n板子 "${board.name}" 当前正由 ${board.locked_by_name || '队友'} 独占锁定，可能正在进行多核争用计时实验。\n\n确定要强制夺回锁吗？`,
    )
    if (!ok) return
  }
  try {
    const res = await boardApi.unlock(board.id, force)
    replaceBoard(res.data)
  } catch (err: any) {
    alert(err.response?.data?.detail || '解锁失败')
  }
}

async function execOnBoard(id: number, presetCmd?: string, presetLabel?: string) {
  const cmd = (presetCmd ?? execCommand.value).trim()
  if (!cmd || execRunningId.value === id) return

  if (cmd === 'clear' || cmd === 'cls') {
    clearBoardExecEntries(id)
    if (presetCmd === undefined) execCommand.value = ''
    return
  }

  execCmdHistory.value.push(cmd)
  execHistoryCursor.value = -1
  if (presetCmd === undefined) {
    execCommand.value = ''
  }

  const nowStr = new Date().toTimeString().slice(0, 8)
  const entryId = execSeq++
  const prevList = execEntriesByBoard.value[id] || []
  const newEntry: QuickExecEntry = {
    id: entryId,
    ts: nowStr,
    label: presetLabel,
    cmd,
    status: 'running',
    output: '正在板端执行...',
  }
  execEntriesByBoard.value = {
    ...execEntriesByBoard.value,
    [id]: [...prevList, newEntry],
  }
  latestExecEntryId.value = entryId
  execRunningId.value = id
  await scrollExecToNewCommandStart(id, entryId, presetCmd === undefined)

  const t0 = performance.now()
  try {
    const res = await boardApi.exec(id, cmd)
    const dur = Math.max(1, Math.round(performance.now() - t0))
    const rawOut = (res.data.output ?? '').replace(/\n+$/, '')
    execEntriesByBoard.value = {
      ...execEntriesByBoard.value,
      [id]: (execEntriesByBoard.value[id] || []).map((e) =>
        e.id === entryId
          ? {
              ...e,
              status: 'ok',
              output: rawOut || '(命令已执行完成，无标准输出)',
              durationMs: dur,
            }
          : e,
      ),
    }
    const targetBoard = boards.value.find((b) => b.id === id)
    if (targetBoard && targetBoard.status === 'offline') {
      checkSingleBoard(id)
    }
  } catch (err: any) {
    const dur = Math.max(1, Math.round(performance.now() - t0))
    execEntriesByBoard.value = {
      ...execEntriesByBoard.value,
      [id]: (execEntriesByBoard.value[id] || []).map((e) =>
        e.id === entryId
          ? {
              ...e,
              status: 'err',
              output: '[ERR] ' + (err.response?.data?.detail || err.message || '执行失败'),
              durationMs: dur,
            }
          : e,
      ),
    }
  } finally {
    execRunningId.value = null
    latestExecEntryId.value = entryId
    await scrollExecToNewCommandStart(id, entryId, presetCmd === undefined)
  }
}

function openEditModal(board: BoardData) {
  editTarget.value = board
  editError.value = ''
  editForm.value = {
    name: board.name,
    board_type: board.board_type || 'linux',
    conn_type: board.conn_type || 'ssh',
    host: board.host || '',
    port: board.port || 22,
    username: board.username || '',
    ssh_password: '',
    clear_ssh_password: false,
    auto_maintain: board.auto_maintain,
    use_jump: !!board.jump_host,
    jump_host: board.jump_host || '',
    jump_port: 22,
    jump_username: '',
    jump_password: '',
    clear_jump_password: false,
    serial_port: board.serial_port || '',
    serial_baud: board.serial_baud || 115200,
    tags: board.tags || '',
    description: board.description || '',
  }
}

async function submitEditBoard() {
  if (!editTarget.value) return
  editError.value = ''
  if (!editForm.value.name.trim()) {
    editError.value = '板卡名称不能为空'
    return
  }
  editSaving.value = true
  try {
    const res = await boardApi.update(editTarget.value.id, {
      name: editForm.value.name.trim(),
      board_type: editForm.value.conn_type === 'serial' ? 'mcu' : editForm.value.board_type,
      conn_type: editForm.value.conn_type,
      host: editForm.value.host.trim(),
      port: editForm.value.port || 22,
      username: editForm.value.username.trim(),
      ssh_password: editForm.value.ssh_password,
      clear_ssh_password: editForm.value.clear_ssh_password,
      auto_maintain: editForm.value.auto_maintain,
      jump_host: editForm.value.use_jump ? editForm.value.jump_host.trim() : '',
      jump_port: editForm.value.jump_port || 22,
      jump_username: editForm.value.use_jump ? editForm.value.jump_username.trim() : '',
      jump_password: editForm.value.use_jump ? editForm.value.jump_password : '',
      clear_jump_password: editForm.value.clear_jump_password,
      serial_port: editForm.value.serial_port.trim(),
      serial_baud: editForm.value.serial_baud || 115200,
      tags: editForm.value.tags,
      description: editForm.value.description,
    })
    replaceBoard(res.data)
    editTarget.value = null
    if (res.data.status === 'offline' && res.data.hw_info?.last_error) {
      apiErrorBanner.value = `配置已保存，但板卡 "${res.data.name}" 探测未连通：${res.data.hw_info.last_error}`
    } else {
      syncBanner.value = `板卡 "${res.data.name}" 配置已更新并完成连通探测`
      setTimeout(() => {
        syncBanner.value = ''
      }, 4000)
    }
  } catch (err: any) {
    editError.value = err.response?.data?.detail || '保存修改失败'
  } finally {
    editSaving.value = false
  }
}

async function confirmDelete() {
  deleteError.value = ''
  if (!deleteTarget.value) return
  try {
    await boardApi.delete(deleteTarget.value.id, deletePassword.value)
    boards.value = boards.value.filter((b) => b.id !== deleteTarget.value!.id)
    deleteTarget.value = null
    deletePassword.value = ''
  } catch (e: any) {
    deleteError.value = e.response?.data?.detail || '删除失败'
  }
}

function getStatusClass(status: string) {
  return (
    {
      online: 'status-online',
      offline: 'status-offline',
      busy: 'status-busy',
      error: 'status-error',
    }[status] || ''
  )
}

function sourceBadgeText(src: string): string {
  if (src === 'ssh_config') return 'SSH Config'
  if (src === 'lan_scan') return '自动发现(SSH)'
  if (src === 'usb_serial') return '自动发现(USB串口)'
  return '手动录入'
}

function tempStatusClass(temp?: number): string {
  if (temp === undefined || temp === null) return ''
  if (temp >= 65) return 'metric-danger'
  if (temp >= 58) return 'metric-warn'
  return 'metric-ok'
}

function formatHeartbeatAgo(isoStr: string | null): string {
  if (!isoStr) return '尚未连通'
  const diffSec = Math.max(0, Math.round((Date.now() - new Date(isoStr).getTime()) / 1000))
  if (diffSec < 5) return '刚刚更新'
  if (diffSec < 60) return `${diffSec}s 前`
  const diffMin = Math.floor(diffSec / 60)
  if (diffMin < 60) return `${diffMin}m 前`
  return new Date(isoStr).toLocaleTimeString()
}

// ==================== 远程电源控制与物理开关按键连接口 ====================
const powerPanelBoardId = ref<number | null>(null)
const powerBusyId = ref<number | null>(null)
const powerActionMsgMap = ref<Record<number, { ok: boolean; text: string }>>({})
const powerConfigTarget = ref<BoardData | null>(null)
const powerPresets = ref<BoardPowerPresetItem[]>([])
const powerSelectedPresetId = ref('')
const powerPresetTip = ref('')
const powerSaving = ref(false)
const powerTesting = ref(false)
const powerModalMsg = ref<{ ok: boolean; text: string } | null>(null)

const powerForm = ref<BoardPowerConfig>({
  driver: 'ssh_soft',
  wiring_mode: 'power_rail',
  wol_mac: '',
  http_method: 'GET',
  on_url: '',
  off_url: '',
  cycle_url: '',
  button_short_url: '',
  button_long_url: '',
  status_url: '',
  auth_token: '',
  clear_auth_token: false,
  headers_json: '',
  on_body: '',
  off_body: '',
  relay_port: 'COM4',
  relay_baud: 9600,
  payload_format: 'hex',
  on_payload: 'A0 01 01 A2',
  off_payload: 'A0 01 00 A1',
  aux_board_id: null,
  gpio_pin: 17,
  active_low: false,
  on_cmd: '',
  off_cmd: '',
  pulse_cmd: '',
  cycle_delay_sec: 3.5,
  pulse_short_ms: 300,
  pulse_long_ms: 4500,
  safe_shutdown_before_off: true,
})

function getBoardPowerSummary(board: BoardData): string {
  const pc = board.hw_info?.power_control
  const drv = pc?.driver || 'ssh_soft'
  if (drv === 'http_webhook') return pc?.wiring_mode === 'physical_button' ? 'HTTP 按键器' : 'HTTP 智能插座'
  if (drv === 'usb_serial_relay') return pc?.wiring_mode === 'physical_button' ? 'USB 继电器按键' : 'USB 继电器供电'
  if (drv === 'aux_gpio') return `辅助板 GPIO${pc?.gpio_pin ?? 17}`
  if (drv === 'custom_cmd') return '自定义控制口'
  return pc?.wol_mac ? 'SSH + WoL唤醒' : 'SSH 软控制'
}

function togglePowerPanel(boardId: number) {
  powerPanelBoardId.value = powerPanelBoardId.value === boardId ? null : boardId
}

async function ensurePowerPresetsLoaded() {
  if (powerPresets.value.length > 0) return
  try {
    const res = await boardApi.powerPresets()
    powerPresets.value = res.data.presets || []
  } catch {
    powerPresets.value = []
  }
}

async function openPowerConfigModal(board: BoardData) {
  await ensurePowerPresetsLoaded()
  const pc = board.hw_info?.power_control
  powerConfigTarget.value = board
  powerSelectedPresetId.value = ''
  powerPresetTip.value = ''
  powerModalMsg.value = null
  powerForm.value = {
    driver: pc?.driver || 'ssh_soft',
    wiring_mode: pc?.wiring_mode || 'power_rail',
    wol_mac: pc?.wol_mac || '',
    http_method: pc?.http_method || 'GET',
    on_url: pc?.on_url || '',
    off_url: pc?.off_url || '',
    cycle_url: pc?.cycle_url || '',
    button_short_url: pc?.button_short_url || '',
    button_long_url: pc?.button_long_url || '',
    status_url: pc?.status_url || '',
    auth_token: '',
    clear_auth_token: false,
    headers_json: pc?.headers_json || '',
    on_body: pc?.on_body || '',
    off_body: pc?.off_body || '',
    relay_port: pc?.relay_port || 'COM4',
    relay_baud: pc?.relay_baud || 9600,
    payload_format: pc?.payload_format || 'hex',
    on_payload: pc?.on_payload || 'A0 01 01 A2',
    off_payload: pc?.off_payload || 'A0 01 00 A1',
    aux_board_id: pc?.aux_board_id ?? null,
    gpio_pin: pc?.gpio_pin ?? 17,
    active_low: Boolean(pc?.active_low),
    on_cmd: pc?.on_cmd || '',
    off_cmd: pc?.off_cmd || '',
    pulse_cmd: pc?.pulse_cmd || '',
    cycle_delay_sec: pc?.cycle_delay_sec ?? 3.5,
    pulse_short_ms: pc?.pulse_short_ms ?? 300,
    pulse_long_ms: pc?.pulse_long_ms ?? 4500,
    safe_shutdown_before_off: pc?.safe_shutdown_before_off !== false,
  }
}

function applyPowerPreset(presetId: string) {
  const found = powerPresets.value.find((p) => p.id === presetId)
  if (!found) return
  powerSelectedPresetId.value = presetId
  powerPresetTip.value = found.tip
  Object.assign(powerForm.value, found.config)
}

async function savePowerConfigOnly(closeAfter = true): Promise<boolean> {
  if (!powerConfigTarget.value) return false
  powerSaving.value = true
  powerModalMsg.value = null
  try {
    const res = await boardApi.savePowerConfig(powerConfigTarget.value.id, powerForm.value)
    replaceBoard(res.data)
    powerConfigTarget.value = res.data
    if (closeAfter) {
      powerConfigTarget.value = null
      syncBanner.value = `已保存 "${res.data.name}" 的远程电源与开关按键连接口配置`
      setTimeout(() => {
        syncBanner.value = ''
      }, 4000)
    }
    return true
  } catch (err: any) {
    powerModalMsg.value = {
      ok: false,
      text: err.response?.data?.detail || err.message || '保存电源连接口配置失败',
    }
    return false
  } finally {
    powerSaving.value = false
  }
}

async function handleTestPowerInterface() {
  if (!powerConfigTarget.value) return
  const savedOk = await savePowerConfigOnly(false)
  if (!savedOk || !powerConfigTarget.value) return
  powerTesting.value = true
  try {
    const res = await boardApi.powerAction(powerConfigTarget.value.id, 'test')
    powerModalMsg.value = { ok: res.data.ok, text: res.data.message }
  } catch (err: any) {
    powerModalMsg.value = {
      ok: false,
      text: err.response?.data?.detail || err.message || '连接口连通测试失败',
    }
  } finally {
    powerTesting.value = false
  }
}

async function triggerBoardPower(
  board: BoardData,
  action: 'on' | 'off' | 'cycle' | 'button_short' | 'button_long' | 'soft_reboot',
) {
  const dangerLabels: Record<string, string> = {
    off: `确定要对开发板 "${board.name}" 执行远程关机/断电吗？`,
    cycle: `确定要对开发板 "${board.name}" 执行断电硬重启 (Power Cycle) 吗？正在运行的进程将中断。`,
    soft_reboot: `确定要向开发板 "${board.name}" 发送 SSH 软重启 (reboot) 指令吗？`,
    button_long: `确定要长按开发板 "${board.name}" 实体电源键 4.5 秒强制关机吗？`,
  }
  if (dangerLabels[action] && !window.confirm(dangerLabels[action])) {
    return
  }
  powerBusyId.value = board.id
  powerActionMsgMap.value[board.id] = { ok: true, text: '正在下发远程开关指令...' }
  try {
    const res = await boardApi.powerAction(board.id, action)
    if (res.data.board) {
      replaceBoard(res.data.board)
    }
    powerActionMsgMap.value[board.id] = { ok: res.data.ok, text: res.data.message }
  } catch (err: any) {
    powerActionMsgMap.value[board.id] = {
      ok: false,
      text: err.response?.data?.detail || err.message || '远程电源操作失败',
    }
  } finally {
    powerBusyId.value = null
  }
}
</script>

<template>
  <div class="boards-page">
    <!-- 顶部自动维护控制台 -->
    <div class="top-hero card">
      <div class="hero-main">
        <div style="display: flex; align-items: center; gap: 10px; flex-wrap: wrap">
          <h2 style="margin: 0">开发板管理</h2>
          <span class="pulse-dot" :class="{ paused: !liveRefresh }"></span>
          <span
            class="rvs-info-dot"
            data-hover-tip="服务端每 20 秒同步本机 ~/.ssh/config 并采集板端架构、温度与定频遥测；节点独占测量期自动静默轮询以防计时抖动；连接异常单次报错并自动熔断重试。"
          >
            自动巡检说明
          </span>
        </div>
        <div class="header-buttons">
          <label class="auto-refresh-toggle" title="每 10 秒自动同步最新遥测快照">
            <input type="checkbox" v-model="liveRefresh" />
            实时刷新
          </label>
          <button
            class="btn-sync"
            :disabled="scanningLan"
            title="一键自动搜索本机直连网口(/24主动扫描)、ARP邻居、.local域名、本机映射端口、~/.ssh/config 及本机 USB 串口开发板"
            @click="openLanScanner"
          >
            {{ scanningLan ? '正在搜索本机板卡...' : '自动搜索本机板卡' }}
          </button>
          <button
            class="btn-oneclick-ssh"
            title="从未配过 SSH 密钥或板端还没开 SSH？网页一键生成密钥、部署免密、写入 ~/.ssh/config，或通过串口/读卡器唤醒 SSH"
            @click="openSshOneClickSetup(null)"
          >
            一键配置 SSH 连接
          </button>
          <button class="btn-scan" :disabled="syncingSsh" @click="handleSyncSsh">
            {{ syncingSsh ? '同步中...' : '同步 SSH Config' }}
          </button>
          <button class="btn-outline" @click="showAddForm = !showAddForm">
            {{ showAddForm ? '收起表单' : '+ 手动接入' }}
          </button>
          <router-link to="/board-setup" class="btn-outline link-btn">接线说明</router-link>
        </div>
      </div>

      <!-- 集群态势概览栏 -->
      <div class="cluster-metrics">
        <div class="cm-item" :data-hover-tip="`其中 ${stats.sshAuto} 台由 ~/.ssh/config 自动纳管`">
          <span class="cm-val">{{ stats.total }}</span>
          <span class="cm-lbl">纳管节点</span>
        </div>
        <div class="cm-item ok" data-hover-tip="SSH 握手与遥测正常的在线节点数">
          <span class="cm-val">{{ stats.online }}</span>
          <span class="cm-lbl">在线连通</span>
        </div>
        <div class="cm-item perf" data-hover-tip="CPUFreq 已锁定 performance 定频模式的节点数">
          <span class="cm-val">{{ stats.perfReady }}</span>
          <span class="cm-lbl">定频就绪</span>
        </div>
        <div class="cm-item busy" data-hover-tip="当前处于排他实验锁定（后台巡检自动静默）的节点数">
          <span class="cm-val">{{ stats.locked }}</span>
          <span class="cm-lbl">独占锁定</span>
        </div>
      </div>

      <div v-if="totalAutoDetectedNew > 0" class="sync-banner" style="display: flex; justify-content: space-between; align-items: center; gap: 10px; flex-wrap: wrap">
        <span>
          [自动感知] 后台检测到本机新接入 <strong>{{ totalAutoDetectedNew }}</strong> 台未纳管开发板
          <template v-if="autoDetectedSsh.length">（SSH: {{ autoDetectedSsh.map((d) => d.hostname || d.ip).join(', ') }}）</template>
          <template v-if="autoDetectedSerial.length">（USB串口: {{ autoDetectedSerial.map((s) => `${s.device} ${s.chip_vendor}`).join(', ') }}）</template>
        </span>
        <button type="button" class="btn-sync" style="padding: 4px 10px; font-size: 12px" @click="openLanScanner">
          查看并一键纳管 →
        </button>
      </div>
      <div v-if="syncBanner" class="sync-banner">[OK] {{ syncBanner }}</div>
      <div v-if="apiErrorBanner" class="error-banner">
        <span>[ERR] {{ apiErrorBanner }}</span>
        <button class="btn-retry-once" @click="retryBackendConnection">单次重刷列表</button>
      </div>
    </div>

    <!-- 手动接入表单（默认纯 SSH，串口/跳板/远程折叠在高级选项中） -->
    <div v-if="showAddForm" class="add-form card">
      <div class="add-form-head">
        <h4>手动补充接入开发板</h4>
        <span class="form-tip">提示：已在服务器 <code>~/.ssh/config</code> 配好免密的板卡无需手填，点上方“同步”即可自动纳管</span>
      </div>

      <div class="form-row form-row-4">
        <div class="form-group">
          <label>设备名称 *</label>
          <input v-model="form.name" placeholder="如: OrangePi5-A76" />
        </div>
        <div v-if="form.conn_type === 'ssh'" class="form-group">
          <label>SSH IP 或主机别名 *</label>
          <input v-model="form.host" placeholder="192.168.138.x 或 ssh 别名" />
        </div>
        <div v-if="form.conn_type === 'ssh'" class="form-group">
          <label>SSH 用户名</label>
          <input v-model="form.username" placeholder="留空则遵循 ~/.ssh/config" />
        </div>
        <div v-if="form.conn_type === 'ssh'" class="form-group">
          <label>SSH 密码（免密可留空）</label>
          <input v-model="form.ssh_password" type="password" placeholder="已配公钥免密则留空" />
        </div>
      </div>

      <!-- 折叠高级选项（跳板机 / 串口 / 远程桥接） -->
      <div class="advanced-drawer">
        <button type="button" class="drawer-toggle" @click="showAdvancedConn = !showAdvancedConn">
          {{ showAdvancedConn ? '▾ 收起高级连接选项' : '▸ 高级选项：SSH 端口与跳板机 / 本地串口 (MCU) / 远程桥接' }}
        </button>

        <div v-if="showAdvancedConn" class="advanced-body">
          <div class="form-row">
            <div class="form-group">
              <label>连接协议</label>
              <select v-model="form.conn_type">
                <option value="ssh">SSH (Linux 开发板 · 默认推荐)</option>
                <option value="serial">本地 USB 串口 (MCU / RTOS)</option>
                <option value="remote">远程 Windows 桥接 (bridge.ps1)</option>
              </select>
            </div>
            <div v-if="form.conn_type === 'ssh'" class="form-group">
              <label>SSH 端口</label>
              <input v-model.number="form.port" type="number" />
            </div>
            <div class="form-group">
              <label>备注说明</label>
              <input v-model="form.description" placeholder="留空则连通后自动采集硬件型号填入" />
            </div>
          </div>

          <div v-if="form.conn_type === 'ssh'" class="jump-toggle">
            <label>
              <input type="checkbox" v-model="form.use_jump" />
              启用 Linux 跳板机 (Jump Host) 隧道转发
            </label>
          </div>
          <div v-if="form.conn_type === 'ssh' && form.use_jump" class="form-row form-row-4 jump-fields">
            <div class="form-group">
              <label>跳板机 IP</label>
              <input v-model="form.jump_host" placeholder="10.65.80.1" />
            </div>
            <div class="form-group">
              <label>跳板端口</label>
              <input v-model.number="form.jump_port" type="number" />
            </div>
            <div class="form-group">
              <label>跳板用户名</label>
              <input v-model="form.jump_username" placeholder="jumpuser" />
            </div>
            <div class="form-group">
              <label>跳板密码</label>
              <input v-model="form.jump_password" type="password" placeholder="免密可留空" />
            </div>
          </div>

          <div v-if="form.conn_type === 'serial'" class="form-row">
            <div class="form-group">
              <label>串口设备号</label>
              <input v-model="form.serial_port" placeholder="COM3 或 /dev/ttyUSB0" />
            </div>
            <div class="form-group">
              <label>波特率</label>
              <input v-model.number="form.serial_baud" type="number" />
            </div>
          </div>

          <div v-if="form.conn_type === 'remote'" class="remote-note">
            <p>添加后自动签发代理 Token，在远端机器执行：<code>Invoke-WebRequest {{ serverUrl }}/static/bridge.ps1 -OutFile bridge.ps1</code></p>
          </div>
        </div>
      </div>

      <p v-if="addError" class="delete-error">{{ addError }}</p>
      <div class="form-submit-row">
        <button class="btn-primary" @click="addBoard">确认接入并自动探测</button>
      </div>
    </div>

    <!-- 板卡矩阵 -->
    <div v-if="loading" class="loading">正在同步服务器板卡列表...</div>
    <div v-else-if="boards.length === 0" class="empty card">
      <p>当前暂未发现已纳管的开发板</p>
      <div class="empty-actions">
        <button class="btn-sync" @click="openLanScanner">自动搜索本机板卡 (网口 / SSH / USB串口)</button>
        <button class="btn-oneclick-ssh" @click="openSshOneClickSetup(null)">一键配置 SSH 连接</button>
        <button class="btn-scan" @click="handleSyncSsh">仅同步 ~/.ssh/config</button>
      </div>
    </div>

    <div v-else class="board-grid">
      <div
        v-for="board in boards"
        :key="board.id"
        class="board-card card"
        :class="{
          'locked-other-card': isLockedByOther(board),
          'locked-me-card': isLockedByMe(board),
          'offline-card': board.status === 'offline',
        }"
      >
        <!-- 卡片顶栏 -->
        <div class="board-header">
          <div class="title-left">
            <span class="board-name">{{ board.name }}</span>
            <span class="board-id">#{{ board.id }}</span>
            <span
              v-if="board.discovery_source && board.discovery_source !== 'ssh_config'"
              class="src-badge"
              :class="board.discovery_source"
            >
              {{ sourceBadgeText(board.discovery_source) }}
            </span>
          </div>
          <div class="status-right">
            <span class="hb-time" :title="board.last_heartbeat || ''">
              {{ formatHeartbeatAgo(board.last_heartbeat) }}
            </span>
            <span class="board-status" :class="getStatusClass(board.status)">
              {{
                {
                  online: '在线',
                  offline: '离线',
                  busy: '独占中',
                  error: '异常',
                }[board.status] || board.status
              }}
            </span>
          </div>
        </div>

        <!-- SSH 端点与别名信息 -->
        <div class="endpoint-bar">
          <template v-if="board.conn_type === 'ssh'">
            <code class="ssh-target">
              ssh {{ board.username ? board.username + '@' : '' }}{{ board.host }}{{ board.port && board.port !== 22 ? ' -p ' + board.port : '' }}
            </code>
            <span v-if="board.ssh_alias && board.ssh_alias !== board.host" class="alias-tag">
              Host: {{ board.ssh_alias }}
            </span>
            <span v-if="board.jump_host" class="jump-badge">跳板 {{ board.jump_host }}</span>
            <span
              v-if="board.hw_info?.compiler_status?.has_board_gcc"
              class="key-tag"
              :title="`板端已装原生编译器: ${board.hw_info.compiler_status.board_gcc_ver}`"
            >
              ✓ {{ board.hw_info.compiler_status.board_gcc_ver }}
            </span>
            <span
              v-else-if="board.hw_info?.compiler_status?.has_host_cross"
              class="alias-tag"
              :title="`板端未装原生 gcc，所有单板/多板压测已自动启用 ${board.hw_info.compiler_status.host_cross_label} 交叉编译兜底；也可点下方「安装GCC」为板端安装原生编译器`"
            >
              交叉编译兜底
            </span>
          </template>
          <template v-else-if="board.conn_type === 'serial'">
            <code class="ssh-target">UART {{ board.serial_port }} @ {{ board.serial_baud }}bps</code>
          </template>
          <template v-else>
            <code class="ssh-target">HTTP Bridge</code>
          </template>
        </div>

        <!-- 精简硬件摘要 + 鼠标悬停弹出完整硬件与巡检状态卡片 -->
        <div v-if="board.conn_type === 'ssh'" class="hw-specs-compact rvs-tip-host">
          <span class="hwc-summary">
            {{ board.hw_info?.cpu_cores ? board.hw_info.cpu_cores + '核 ' : '' }}{{ board.hw_info?.cpu_name || board.hw_info?.arch || board.hw_info?.model || '待探测架构' }}
            <template v-if="board.hw_info?.llc_kb"> · LLC {{ board.hw_info.llc_kb }} KiB</template>
          </span>
          <span class="rvs-info-dot">硬件与巡检详情</span>
          <div class="rvs-tip-pop align-right">
            <strong>{{ board.name }} (#{{ board.id }}) 硬件与巡检画像</strong>
            <div class="rvs-tip-row"><span>板卡型号</span><span>{{ board.hw_info?.model || board.description || '—' }}</span></div>
            <div class="rvs-tip-row"><span>CPU 主频</span><span>{{ board.hw_info?.freq_mhz ? `${board.hw_info.freq_mhz} MHz` : '—' }}</span></div>
            <div class="rvs-tip-row"><span>末级缓存 C_LLC</span><span>{{ board.hw_info?.llc_kb ? `${board.hw_info.llc_kb} KiB` : '—' }}</span></div>
            <div class="rvs-tip-row"><span>内核版本</span><span>{{ board.hw_info?.kernel || '—' }}</span></div>
            <div class="rvs-tip-row"><span>编译环境</span><span>{{ board.hw_info?.compiler_status?.effective_label || board.hw_info?.gcc_ver || '—' }}</span></div>
            <div class="rvs-tip-row"><span>系统负载 LoadAvg</span><span>{{ board.hw_info?.load_avg || '—' }}</span></div>
            <div class="rvs-tip-row"><span>最近心跳</span><span>{{ formatHeartbeatAgo(board.last_heartbeat) }}</span></div>
          </div>
        </div>
        <p v-else-if="board.description" class="board-desc">{{ board.description }}</p>

        <!-- 多核争用实验核心三项实时遥测仪表 -->
        <div v-if="board.conn_type === 'ssh'" class="telemetry-grid">
          <div class="tele-cell" :class="tempStatusClass(board.hw_info?.temp_c)">
            <span class="tele-label">温度</span>
            <span class="tele-val">
              {{ board.hw_info?.temp_c !== undefined ? `${board.hw_info.temp_c} °C` : '—' }}
            </span>
          </div>
          <div
            class="tele-cell"
            :class="
              board.hw_info?.governor === 'performance'
                ? 'metric-ok'
                : board.hw_info?.governor
                  ? 'metric-warn'
                  : ''
            "
          >
            <span class="tele-label">调频模式</span>
            <span class="tele-val">
              {{ board.hw_info?.governor || '—' }}
            </span>
          </div>
          <div class="tele-cell">
            <span class="tele-label">/dev/shm · 内存</span>
            <span class="tele-val">
              <template v-if="board.hw_info?.shm_avail_mb !== undefined">
                {{ board.hw_info.shm_avail_mb }}M / {{ board.hw_info.mem_avail_mb ?? '?' }}M
              </template>
              <template v-else>—</template>
            </span>
          </div>
        </div>

        <!-- 连接失败具体根因横幅（仅异常时显示） -->
        <div
          v-if="board.hw_info?.last_error && (board.status === 'offline' || board.status === 'error')"
          class="conn-error-box"
          data-hover-tip="已自动熔断后台重复重试，确认网络/路由后点击下方「探测」执行单次重测"
        >
          <div class="ce-main">连接失败：{{ board.hw_info.last_error }}</div>
        </div>

        <!-- 简洁单行占用与预约状态条 -->
        <div class="guard-strip" :class="{ locked: !!board.locked_by, halted: !!board.hw_info?.retry_halted }">
          <div class="guard-left">
            <span v-if="isLockedByMe(board)" class="lock-text me">当前用户独占锁定 · 后台巡检已静默</span>
            <span v-else-if="isLockedByOther(board)" class="lock-text other">{{ board.locked_by_name || '成员' }} 独占实验中</span>
            <span v-else-if="board.hw_info?.retry_halted" class="lock-text halted" title="后台每 20s 轻量检测端口握手，板卡上电连通后自动自愈恢复在线">离线待机 · 上电后自动恢复</span>
            <span v-else-if="!board.auto_maintain" class="lock-text paused">已暂停自动巡检</span>
            <span v-else class="lock-text free">空闲就绪 · 20s 周期巡检</span>
          </div>
          <span
            v-if="activeBookings.has(board.id)"
            class="booking-pill ok"
          >
            预约生效
          </span>
          <router-link v-else-if="!userStore.isAdmin" to="/calendar" class="booking-pill warn">预约时段 →</router-link>
        </div>

        <!-- 按钮操作栏 -->
        <div class="board-actions">
          <!-- 排他锁 -->
          <button
            v-if="!board.locked_by"
            class="btn-sm btn-lock"
            @click="handleLock(board)"
            title="锁定后禁止他人操作，并自动暂停后台 SSH 轮询以确保零噪声计时"
          >
            锁定独占
          </button>
          <button
            v-else-if="isLockedByMe(board)"
            class="btn-sm btn-unlock"
            @click="handleUnlock(board, false)"
          >
            释放锁并恢复遥测
          </button>
          <button
            v-else-if="userStore.isAdmin"
            class="btn-sm btn-force-unlock"
            @click="handleUnlock(board, true)"
          >
            强制解锁
          </button>

          <!-- 终端与命令入口（队友锁定时隐藏防误触） -->
          <template v-if="!isLockedByOther(board)">
            <router-link
              v-if="board.conn_type === 'ssh'"
              :to="'/ssh-terminal/' + board.id"
              class="btn-sm btn-terminal"
            >
              SSH 终端
            </router-link>
            <router-link
              v-else-if="board.conn_type === 'serial'"
              :to="'/terminal/' + board.id"
              class="btn-sm btn-terminal"
            >
              串口终端
            </router-link>
            <router-link
              v-else-if="board.conn_type === 'remote'"
              :to="'/bridge-terminal/' + board.id"
              class="btn-sm btn-terminal"
            >
              远程终端
            </router-link>
            <button
              class="btn-sm"
              :class="{ 'btn-maint': execBoardId === board.id }"
              @click="toggleQuickExecPanel(board.id)"
            >
              {{ execBoardId === board.id ? '▾ 收起快捷指令' : '快捷指令' }}
            </button>
            <button
              class="btn-sm btn-power-toggle"
              :class="{ active: powerPanelBoardId === board.id }"
              title="远程开关机、断电硬重启、点按实体电源/复位按键及外部开关硬件接口配置"
              @click="togglePowerPanel(board.id)"
            >
              {{ powerPanelBoardId === board.id ? '▾ 远程开关' : '远程开关' }}
            </button>
          </template>

          <button
            class="btn-sm"
            :disabled="probingId === board.id || !!board.locked_by"
            @click="checkSingleBoard(board.id)"
            :title="board.locked_by ? '锁定期内禁止探测以免干扰实验' : '立即探测刷新硬件与温度遥测'"
          >
            {{ probingId === board.id ? '探测中...' : '探测' }}
          </button>

          <button
            v-if="board.conn_type === 'ssh'"
            class="btn-sm btn-maint"
            :class="{ off: !board.auto_maintain }"
            @click="handleToggleMaintain(board)"
            title="开启或暂停后台定时 SSH 心跳遥测"
          >
            {{ board.auto_maintain ? '巡检:开' : '巡检:关' }}
          </button>

          <button
            v-if="board.conn_type === 'ssh' && !board.hw_info?.compiler_status?.has_board_gcc && (userStore.isAdmin || !isLockedByOther(board))"
            class="btn-sm"
            title="板端未预装原生 gcc（当前压测已由服务器交叉编译自动兜底）；点击可通过 SSH 隧道代理为板端一键安装原生 gcc（即使网线直连无外网也可安装）"
            @click="openInstallGccModal(board)"
          >
            安装GCC
          </button>

          <button
            v-if="board.conn_type === 'ssh' && (userStore.isAdmin || !isLockedByOther(board))"
            class="btn-sm"
            title="一键为该开发板自动配置/更新本机免密 SSH 公钥与 ~/.ssh/config"
            @click="openSshOneClickSetup({ board_id: board.id, name: board.name, host: board.host, port: board.port, username: board.username })"
          >
            免密配置
          </button>

          <button
            v-if="userStore.isAdmin || !isLockedByOther(board)"
            class="btn-sm"
            @click="openEditModal(board)"
            title="修改 IP、SSH 账号密码或连接方式"
          >
            编辑
          </button>

          <button
            v-if="userStore.isAdmin"
            class="btn-sm btn-delete"
            @click="deleteTarget = board; deletePassword = ''; deleteError = ''"
            title="移除该板卡"
          >
            移除
          </button>
        </div>

        <!-- 内嵌远程电源与物理开关按键操作栏 -->
        <div
          v-if="powerPanelBoardId === board.id && !isLockedByOther(board)"
          class="power-ctl-panel"
        >
          <div class="pcp-head">
            <div class="pcp-left">
              <strong class="pcp-title">远程电源与开关按键控制</strong>
              <span
                class="pcp-drv-badge"
                :class="{ hw: board.hw_info?.power_control?.has_hardware_switch }"
              >
                当前接口：{{ getBoardPowerSummary(board) }}
              </span>
            </div>
            <button
              type="button"
              class="pcp-cfg-btn"
              @click="openPowerConfigModal(board)"
            >
              配置开关连接口
            </button>
          </div>

          <div class="pcp-btn-row">
            <button
              type="button"
              class="pcp-btn on"
              :disabled="powerBusyId === board.id"
              title="通过外部智能插座/USB继电器/GPIO上电开机，或发送 WoL 唤醒包"
              @click="triggerBoardPower(board, 'on')"
            >
              远程开机 / 上电
            </button>

            <button
              type="button"
              class="pcp-btn pulse"
              :disabled="powerBusyId === board.id"
              :title="`脉冲短接开发板实体 PWR_BTN / RUN / RESET 按键 (${board.hw_info?.power_control?.pulse_short_ms || 300}ms)，等效人手按一下实体按键`"
              @click="triggerBoardPower(board, 'button_short')"
            >
              点按实体开关/复位键
            </button>

            <button
              type="button"
              class="pcp-btn cycle"
              :disabled="powerBusyId === board.id"
              title="外部断电放电后再重新上电（专治极限压测死机/SSH 卡死；未配硬件开关时回退软重启）"
              @click="triggerBoardPower(board, 'cycle')"
            >
              断电硬重启
            </button>

            <button
              v-if="board.conn_type === 'ssh'"
              type="button"
              class="pcp-btn soft"
              :disabled="powerBusyId === board.id || board.status !== 'online'"
              title="免外设通过 SSH 发送 sync && sudo reboot 安全软重启"
              @click="triggerBoardPower(board, 'soft_reboot')"
            >
              SSH 软重启
            </button>

            <button
              type="button"
              class="pcp-btn off"
              :disabled="powerBusyId === board.id"
              title="先行 SSH sync 安全落盘（若在线），再切断外部供电或长按电源键关机"
              @click="triggerBoardPower(board, 'off')"
            >
              关机 / 断电
            </button>
          </div>

          <div
            v-if="!board.hw_info?.power_control?.has_hardware_switch"
            class="pcp-hint"
          >
            提示：树莓派等嵌入式板卡无主板 BMC，纯 SSH 关机或死机后无法靠纯软件重新开机；点击右上「配置开关连接口」可接入<strong>智能插座 HTTP 接口、USB 继电器（串接电源或并联实体按键）或辅助板 GPIO</strong>实现随时远程上下电与点按实体键。
          </div>

          <div
            v-if="powerActionMsgMap[board.id]"
            class="pcp-feedback"
            :class="powerActionMsgMap[board.id].ok ? 'ok' : 'err'"
          >
            {{ powerActionMsgMap[board.id].text }}
          </div>
        </div>

        <!-- 内嵌一键快捷指令面板（主打一键点按巡检/维护，输出自动对齐到新发送命令起始处；长交互引导至大窗 SSH 终端） -->
        <div
          v-if="execBoardId === board.id && !isLockedByOther(board)"
          :ref="(el) => setExecPanelRef(board.id, el)"
          class="exec-panel"
        >
          <div class="exec-btn-deck">
            <div class="ebd-top">
              <span class="ebd-title">一键快捷指令</span>
              <div class="ebd-tools">
                <button
                  type="button"
                  class="ebd-tool-btn"
                  :class="{ active: showAddQuickBtnForm }"
                  @click="showAddQuickBtnForm = !showAddQuickBtnForm"
                >
                  + 自定义按键
                </button>
                <button
                  type="button"
                  class="ebd-tool-btn"
                  :class="{ active: showManualCmdInput }"
                  @click="showManualCmdInput = !showManualCmdInput"
                >
                  {{ showManualCmdInput ? '▾ 收起输入' : '$ 手输单条' }}
                </button>
                <button
                  v-if="getBoardExecEntries(board.id).length > 0"
                  type="button"
                  class="ebd-tool-btn clear"
                  @click="clearBoardExecEntries(board.id)"
                >
                  清空 ({{ getBoardExecEntries(board.id).length }})
                </button>
                <router-link
                  v-if="board.conn_type === 'ssh'"
                  :to="'/ssh-terminal/' + board.id"
                  class="ebd-tool-link"
                  title="多轮交互或长篇日志阅读建议使用独立大窗口 SSH 终端"
                >
                  ↗ 大窗终端
                </router-link>
              </div>
            </div>

            <!-- SSH Linux 板卡分类一键按钮 -->
            <template v-if="board.conn_type === 'ssh'">
              <div class="ebd-group-row">
                <span class="ebd-grp-lbl">状态与目录</span>
                <div class="ebd-pills">
                  <button
                    v-for="qb in BUILTIN_SSH_QUICK_BTNS.filter((b) => b.group === 'inspect')"
                    :key="qb.key"
                    type="button"
                    class="qb-pill"
                    :disabled="execRunningId === board.id"
                    :title="`${qb.tip}\n$ ${qb.cmd}`"
                    @click="execOnBoard(board.id, qb.cmd, qb.label)"
                  >
                    {{ qb.label }}
                  </button>
                </div>
              </div>

              <div class="ebd-group-row">
                <span class="ebd-grp-lbl">硬件与维护</span>
                <div class="ebd-pills">
                  <button
                    v-for="qb in BUILTIN_SSH_QUICK_BTNS.filter((b) => b.group === 'rt_maint')"
                    :key="qb.key"
                    type="button"
                    class="qb-pill maint"
                    :disabled="execRunningId === board.id"
                    :title="`${qb.tip}\n$ ${qb.cmd}`"
                    @click="execOnBoard(board.id, qb.cmd, qb.label)"
                  >
                    {{ qb.label }}
                  </button>
                </div>
              </div>
            </template>

            <!-- 串口 MCU 板卡一键按钮 -->
            <div v-else class="ebd-group-row">
              <span class="ebd-grp-lbl">常用指令</span>
              <div class="ebd-pills">
                <button
                  v-for="qb in BUILTIN_SERIAL_QUICK_BTNS"
                  :key="qb.key"
                  type="button"
                  class="qb-pill"
                  :disabled="execRunningId === board.id"
                  :title="qb.tip"
                  @click="execOnBoard(board.id, qb.cmd, qb.label)"
                >
                  {{ qb.label }}
                </button>
              </div>
            </div>

            <!-- 用户自定义保存的一键快捷按键 -->
            <div v-if="customQuickBtns.length > 0" class="ebd-group-row">
              <span class="ebd-grp-lbl">我的按键</span>
              <div class="ebd-pills">
                <span v-for="cb in customQuickBtns" :key="cb.key" class="qb-custom-wrap">
                  <button
                    type="button"
                    class="qb-pill custom"
                    :disabled="execRunningId === board.id"
                    :title="cb.tip"
                    @click="execOnBoard(board.id, cb.cmd, cb.label)"
                  >
                    {{ cb.label }}
                  </button>
                  <button
                    type="button"
                    class="qb-del"
                    title="移除该自定义按键"
                    @click.stop="removeCustomQuickBtn(cb.key)"
                  >
                    ×
                  </button>
                </span>
              </div>
            </div>

            <!-- 新增自定义快捷按键小表单（按需点开） -->
            <div v-if="showAddQuickBtnForm" class="ebd-add-row">
              <input v-model="newQuickLabel" placeholder="按键名称（如: 测试目录）" class="ebd-inp short" />
              <input
                v-model="newQuickCmd"
                placeholder="绑定命令（如: ls -lh ~/benchmarks）"
                class="ebd-inp"
                @keyup.enter="addCustomQuickBtn"
              />
              <button
                type="button"
                class="btn-sm btn-terminal"
                :disabled="!newQuickLabel.trim() || !newQuickCmd.trim()"
                @click="addCustomQuickBtn"
              >
                保存按键
              </button>
            </div>

            <!-- 按需展开的临时手输单条命令栏（默认收起，避免与大窗 SSH 终端重复） -->
            <div v-if="showManualCmdInput" class="term-input">
              <span class="prompt">$</span>
              <input
                :ref="(el) => setTermInputRef(board.id, el)"
                v-model="execCommand"
                :disabled="execRunningId === board.id"
                placeholder="临时手输单条命令回车执行（↑/↓ 历史命令）..."
                @keydown="onExecInputKeydown($event, board.id)"
              />
              <button
                class="btn-sm"
                :disabled="execRunningId === board.id || !execCommand.trim()"
                @click="execOnBoard(board.id)"
              >
                {{ execRunningId === board.id ? '执行中...' : '执行' }}
              </button>
            </div>
          </div>

          <!-- 输出结果区：滚动条自动定位至【新发送命令起始处】，方便从命令头与第 1 行开始阅读 -->
          <div
            v-if="getBoardExecEntries(board.id).length > 0"
            :ref="(el) => setTermOutputRef(board.id, el)"
            class="term-output"
          >
            <div
              v-for="item in getBoardExecEntries(board.id)"
              :key="item.id"
              :ref="(el) => setTermEntryRef(board.id, item.id, el)"
              class="term-entry"
              :class="{
                latest: latestExecEntryId === item.id,
                running: item.status === 'running',
                err: item.status === 'err',
              }"
            >
              <div class="te-head">
                <span class="te-cmd">
                  <span v-if="item.label" class="te-label-tag">{{ item.label }}</span>
                  <i class="te-prompt">$</i> {{ item.cmd }}
                </span>
                <span class="te-meta">
                  <template v-if="item.status === 'running'">执行中...</template>
                  <template v-else>
                    {{ item.ts }} · {{ item.durationMs }}ms ·
                    <strong :class="item.status === 'ok' ? 'ok' : 'err'">
                      {{ item.status === 'ok' ? 'OK' : 'ERR' }}
                    </strong>
                  </template>
                </span>
              </div>
              <pre class="te-out">{{ item.output }}</pre>
            </div>
          </div>
        </div>
      </div>
    </div>

    <!-- ===== 全通道自动搜索本机开发板弹窗 (SSH Config + 直连网口/mDNS/本机映射 + USB 串口) ===== -->
    <div v-if="showScanModal" class="modal-overlay" @click.self="showScanModal = false">
      <div class="scan-modal">
        <div class="scan-head">
          <div>
            <h3>自动搜索本机开发板</h3>
            <p>同时检索本机 <code>~/.ssh/config</code>、直连网卡 <code>/24</code> 子网、<code>.local</code> mDNS、本机端口转发及 USB 串口设备</p>
          </div>
          <button class="btn-sm" :disabled="scanningLan" @click="openLanScanner">
            {{ scanningLan ? '搜索中...' : '↻ 重新搜索' }}
          </button>
        </div>

        <div v-if="scanningLan" class="loading">
          正在并发探测本机直连网卡子网、mDNS 域名、SSH 握手与 USB 串口硬件...
        </div>

        <template v-else>
          <!-- 搜索结果摘要条 -->
          <div v-if="discoverySummary" class="disc-summary-bar">
            <span>
              SSH Config 已同步 <strong>{{ discoverySyncStats?.total_config_hosts || 0 }}</strong> 台
              <template v-if="discoverySyncStats?.added">（新增 {{ discoverySyncStats.added }} 台）</template>
            </span>
            <span>·</span>
            <span>网口/SSH 在线 <strong>{{ discoverySummary.ssh_found }}</strong> 台</span>
            <span>·</span>
            <span>USB 串口开发板 <strong>{{ discoverySummary.usb_serial_found }}</strong> 台</span>
            <span
              v-if="discoverySummary.scanned_interfaces.length > 0"
              class="disc-ifaces-tip"
              :data-hover-tip="`已主动扫描本机网卡:\n${discoverySummary.scanned_interfaces.join('\n')}`"
              data-hover-pos="right"
            >
              查看已扫网卡 ({{ discoverySummary.scanned_interfaces.length }})
            </span>
          </div>

          <!-- 两级通道切换页签 -->
          <div class="disc-tabs">
            <button
              type="button"
              :class="{ active: scanTab === 'ssh' }"
              @click="scanTab = 'ssh'"
            >
              网口 / SSH / 端口映射 ({{ lanCandidates.length }})
            </button>
            <button
              type="button"
              :class="{ active: scanTab === 'serial' }"
              @click="scanTab = 'serial'"
            >
              本机 USB 串口 / 调试器 ({{ usbSerialBoards.length }})
            </button>
          </div>

          <!-- 通道 A：网口 / SSH / mDNS / 本机映射端口 -->
          <div v-if="scanTab === 'ssh'">
            <div v-if="lanCandidates.length === 0" class="empty compact-empty">
              当前未在本机直连网段、mDNS 或映射端口上探测到开机在线的 SSH 开发板（已配置在 <code>~/.ssh/config</code> 的板卡已同步至主列表；请确认板卡已上电并连好网线）。
            </div>
            <div v-else class="scan-list">
              <div
                v-for="dev in lanCandidates"
                :key="`${dev.ip}:${dev.port}`"
                class="scan-item"
              >
                <div
                  class="scan-info"
                  :data-hover-tip="`网卡通道: ${dev.interface}\nMAC: ${dev.mac}\nSSH 标识: ${dev.ssh_banner}`"
                  data-hover-pos="left"
                >
                  <div class="scan-top">
                    <strong class="scan-ip">{{ dev.hostname ? `${dev.hostname} (${dev.ip})` : `${dev.ip}:${dev.port}` }}</strong>
                    <span class="vendor-tag" :class="{ rpi: dev.vendor.includes('Raspberry') }">
                      {{ dev.vendor }}
                    </span>
                    <span v-if="dev.has_local_key" class="key-tag">已配免密密钥</span>
                    <button
                      type="button"
                      class="scan-exp-btn"
                      @click="toggleScanDetail(`ssh:${dev.ip}:${dev.port}`)"
                    >
                      {{ expandedScanKeys[`ssh:${dev.ip}:${dev.port}`] ? '▾' : '▸' }}
                    </button>
                  </div>
                  <div v-if="expandedScanKeys[`ssh:${dev.ip}:${dev.port}`]" class="scan-detail-line">
                    <span class="iface-tag">{{ dev.interface }}</span>
                    <span class="mac-tag">MAC: {{ dev.mac }}</span>
                    <code class="scan-banner">{{ dev.ssh_banner }}</code>
                  </div>
                </div>

                <div v-if="dev.already_managed" class="scan-managed">✓ 已纳管</div>
                <div v-else class="scan-adopt-form">
                  <input v-model="adoptNameMap[`${dev.ip}:${dev.port}`]" placeholder="板卡名称" class="inp-sm" />
                  <input v-model="adoptUserMap[`${dev.ip}:${dev.port}`]" placeholder="SSH用户" class="inp-xs" />
                  <input
                    v-model="adoptPassMap[`${dev.ip}:${dev.port}`]"
                    type="password"
                    placeholder="密码(免密留空)"
                    class="inp-sm"
                  />
                  <button
                    class="btn-adopt"
                    :disabled="adoptingIp === `${dev.ip}:${dev.port}`"
                    :title="dev.has_local_key ? '使用已有免密密钥直接纳管' : '输一次初始密码，自动生成并注入免密公钥、写入 ~/.ssh/config 并纳管'"
                    @click="handleAdoptDevice(dev)"
                  >
                    {{ adoptingIp === `${dev.ip}:${dev.port}` ? '自动配置中...' : dev.has_local_key ? '一键纳管' : '一键配免密并纳管' }}
                  </button>
                  <button
                    type="button"
                    class="btn-sm"
                    title="打开完整的一键 SSH 配置面板（含常见账号提示、跳板机与 gcc 自动检查）"
                    @click="showScanModal = false; openSshOneClickSetup({ name: adoptNameMap[`${dev.ip}:${dev.port}`], host: dev.ip, port: dev.port, username: adoptUserMap[`${dev.ip}:${dev.port}`] || dev.suggested_user })"
                  >
                    向导
                  </button>
                </div>
              </div>
            </div>
          </div>

          <!-- 通道 B：本机 USB 串口 / 板载调试器 (CH340 / CP210x / ST-Link / ESP32 / J-Link / Pico) -->
          <div v-else>
            <div v-if="usbSerialBoards.length === 0" class="empty compact-empty">
              未检测到外接 USB 转串口或板载调试器（如 CH340、CP2102、FTDI、ST-Link、ESP32、RP2040、J-Link）。请确认 USB 数据线已插入本机。
            </div>
            <div v-else class="scan-list">
              <div v-for="sp in usbSerialBoards" :key="sp.device" class="scan-item">
                <div
                  class="scan-info"
                  :data-hover-tip="`设备描述: ${sp.description}\n芯片厂商: ${sp.chip_vendor}${sp.vid_pid ? ' (VID:PID ' + sp.vid_pid + ')' : ''}\n硬件ID: ${sp.hwid}`"
                  data-hover-pos="left"
                >
                  <div class="scan-top">
                    <strong class="scan-ip">{{ sp.device }}</strong>
                    <span class="vendor-tag">{{ sp.chip_vendor }}</span>
                    <span class="key-tag">{{ sp.board_hint }}</span>
                    <button
                      type="button"
                      class="scan-exp-btn"
                      @click="toggleScanDetail(`ser:${sp.device}`)"
                    >
                      {{ expandedScanKeys[`ser:${sp.device}`] ? '▾' : '▸' }}
                    </button>
                  </div>
                  <div v-if="expandedScanKeys[`ser:${sp.device}`]" class="scan-detail-line">
                    <span>{{ sp.description }}</span>
                    <span v-if="sp.vid_pid" class="mac-tag">USB {{ sp.vid_pid }}</span>
                    <code class="scan-banner">{{ sp.hwid }}</code>
                  </div>
                </div>

                <div v-if="sp.already_managed" class="scan-managed">✓ 已纳管</div>
                <div v-else class="scan-adopt-form">
                  <input v-model="adoptSerialNameMap[sp.device]" placeholder="板卡名称" class="inp-sm" />
                  <select v-model.number="adoptSerialBaudMap[sp.device]" class="inp-xs">
                    <option :value="115200">115200</option>
                    <option :value="921600">921600</option>
                    <option :value="57600">57600</option>
                    <option :value="9600">9600</option>
                  </select>
                  <button
                    class="btn-adopt"
                    :disabled="adoptingSerialPort === sp.device"
                    @click="handleAdoptSerialDevice(sp)"
                  >
                    {{ adoptingSerialPort === sp.device ? '接入中...' : '一键纳管' }}
                  </button>
                </div>
              </div>
            </div>

            <!-- 默认折叠系统蓝牙/主板传统 COM 口，避免干扰开发板列表 -->
            <div v-if="systemOrBtSerialPorts.length > 0" class="sys-serial-fold">
              <button
                type="button"
                class="drawer-toggle"
                @click="showSystemSerialPorts = !showSystemSerialPorts"
              >
                {{ showSystemSerialPorts ? '▾ 收起' : '▸ 显示' }}本机蓝牙与主板传统串口 ({{ systemOrBtSerialPorts.length }})
              </button>
              <div v-if="showSystemSerialPorts" class="scan-list" style="margin-top: 8px">
                <div v-for="sp in systemOrBtSerialPorts" :key="sp.device" class="scan-item">
                  <div class="scan-info" :title="sp.hwid">
                    <div class="scan-top">
                      <strong class="scan-ip">{{ sp.device }}</strong>
                      <span class="iface-tag">{{ sp.description }}</span>
                    </div>
                  </div>
                  <div v-if="sp.already_managed" class="scan-managed">✓ 已纳管</div>
                  <div v-else class="scan-adopt-form">
                    <input v-model="adoptSerialNameMap[sp.device]" placeholder="名称" class="inp-sm" />
                    <select v-model.number="adoptSerialBaudMap[sp.device]" class="inp-xs">
                      <option :value="115200">115200</option>
                      <option :value="9600">9600</option>
                    </select>
                    <button
                      class="btn-adopt"
                      :disabled="adoptingSerialPort === sp.device"
                      @click="handleAdoptSerialDevice(sp)"
                    >
                      接入
                    </button>
                  </div>
                </div>
              </div>
            </div>
          </div>
        </template>

        <div class="delete-buttons">
          <button class="btn-cancel" @click="showScanModal = false">关闭</button>
        </div>
      </div>
    </div>

    <!-- ===== 编辑板卡配置弹窗 ===== -->
    <div v-if="editTarget" class="modal-overlay" @click.self="editTarget = null">
      <div class="scan-modal">
        <div class="scan-head">
          <div>
            <h3>编辑节点连接配置 — #{{ editTarget.id }} {{ editTarget.name }}</h3>
            <p>修改保存后自动断开旧缓存会话并执行单次连通探测（密码留空则保留原配置）</p>
          </div>
          <button class="btn-sm" @click="editTarget = null">关闭</button>
        </div>

        <div class="form-row">
          <div class="form-group">
            <label>板卡名称 *</label>
            <input v-model="editForm.name" />
          </div>
          <div class="form-group">
            <label>连接协议</label>
            <select v-model="editForm.conn_type">
              <option value="ssh">SSH (Linux 开发板)</option>
              <option value="serial">本地 USB 串口 (MCU)</option>
              <option value="remote">远程 HTTP 桥接</option>
            </select>
          </div>
          <div class="form-group">
            <label>备注说明</label>
            <input v-model="editForm.description" />
          </div>
        </div>

        <template v-if="editForm.conn_type === 'ssh'">
          <div class="form-row form-row-4" style="margin-top: 10px">
            <div class="form-group">
              <label>SSH 主机 IP 或别名 *</label>
              <input v-model="editForm.host" placeholder="192.168.138.41" />
            </div>
            <div class="form-group">
              <label>SSH 端口</label>
              <input v-model.number="editForm.port" type="number" />
            </div>
            <div class="form-group">
              <label>SSH 用户名</label>
              <input v-model="editForm.username" placeholder="如 pxy / pi / root" />
            </div>
            <div class="form-group">
              <label>新 SSH 密码（留空不改）</label>
              <input v-model="editForm.ssh_password" type="password" placeholder="留空保持不变" />
            </div>
          </div>

          <div class="jump-toggle" style="margin-top: 10px; display: flex; gap: 18px; flex-wrap: wrap">
            <label>
              <input type="checkbox" v-model="editForm.auto_maintain" />
              开启后台 20s 定时遥测维护
            </label>
            <label>
              <input type="checkbox" v-model="editForm.clear_ssh_password" />
              清空已存密码（改用本机 SSH 公钥免密）
            </label>
            <label>
              <input type="checkbox" v-model="editForm.use_jump" />
              通过 Linux 跳板机 (Jump Host) 连接
            </label>
          </div>

          <div v-if="editForm.use_jump" class="form-row form-row-4 jump-fields" style="margin-top: 10px">
            <div class="form-group">
              <label>跳板机 IP</label>
              <input v-model="editForm.jump_host" />
            </div>
            <div class="form-group">
              <label>跳板端口</label>
              <input v-model.number="editForm.jump_port" type="number" />
            </div>
            <div class="form-group">
              <label>跳板用户名</label>
              <input v-model="editForm.jump_username" />
            </div>
            <div class="form-group">
              <label>跳板新密码（留空不改）</label>
              <input v-model="editForm.jump_password" type="password" />
            </div>
          </div>
        </template>

        <template v-else-if="editForm.conn_type === 'serial'">
          <div class="form-row" style="margin-top: 10px">
            <div class="form-group">
              <label>串口设备号</label>
              <input v-model="editForm.serial_port" placeholder="COM3 或 /dev/ttyUSB0" />
            </div>
            <div class="form-group">
              <label>波特率</label>
              <input v-model.number="editForm.serial_baud" type="number" />
            </div>
          </div>
        </template>

        <p v-if="editError" class="delete-error" style="margin-top: 10px">{{ editError }}</p>
        <div class="delete-buttons">
          <button class="btn-cancel" @click="editTarget = null">取消</button>
          <button class="btn-primary" :disabled="editSaving" @click="submitEditBoard">
            {{ editSaving ? '正在保存并探测...' : '保存并重新探测' }}
          </button>
        </div>
      </div>
    </div>

    <!-- ===== 远程电源与物理开关按键连接口配置弹窗 ===== -->
    <div v-if="powerConfigTarget" class="modal-overlay" @click.self="powerConfigTarget = null">
      <div class="scan-modal power-cfg-modal">
        <div class="scan-head">
          <div>
            <h3>配置远程电源与物理开关按键连接口 — #{{ powerConfigTarget.id }} {{ powerConfigTarget.name }}</h3>
            <p>支持智能插座/PDU 网络接口、USB 串口继电器（供电通断或并联开发板实体开机/复位按键）、辅助树莓派 GPIO 及自定义脚本</p>
          </div>
          <button class="btn-sm" @click="powerConfigTarget = null">关闭</button>
        </div>

        <!-- 一键套用常用硬件连接方案 -->
        <div class="pcm-preset-box">
          <div class="pcm-row-inline">
            <label class="pcm-lbl">常用硬件接线方案一键套用：</label>
            <select
              :value="powerSelectedPresetId"
              class="pcm-sel"
              @change="applyPowerPreset(($event.target as HTMLSelectElement).value)"
            >
              <option value="">-- 选择常见智能插座 / USB 继电器 / 实体按键改装模板 --</option>
              <option v-for="pt in powerPresets" :key="pt.id" :value="pt.id">
                {{ pt.name }}
              </option>
            </select>
          </div>
          <div v-if="powerPresetTip" class="pcm-tip-banner">
            <strong>硬件接线提示：</strong>{{ powerPresetTip }}
          </div>
        </div>

        <div class="form-row" style="margin-top: 10px">
          <div class="form-group">
            <label>开关连接口类型</label>
            <select v-model="powerForm.driver">
              <option value="ssh_soft">SSH 软控制 + Wake-on-LAN (免外设默认)</option>
              <option value="http_webhook">HTTP 智能插座 / 网络继电器 / PDU / 按键器</option>
              <option value="usb_serial_relay">本机 USB 串口继电器模块 (CH340 LCUS-1 等)</option>
              <option value="aux_gpio">辅助管理板 GPIO 控制口 (另一块常开树莓派)</option>
              <option value="custom_cmd">自定义宿主机命令 / uhubctl USB 单口供电</option>
            </select>
          </div>

          <div v-if="powerForm.driver !== 'ssh_soft'" class="form-group">
            <label>物理接线形态</label>
            <select v-model="powerForm.wiring_mode">
              <option value="power_rail">供电通断模式（串接 5V/12V/220V 电源，通电即开机）</option>
              <option value="physical_button">并联实体按键脉冲模式（并联板载 PWR_BTN / RUN / RESET 键）</option>
            </select>
          </div>

          <div class="form-group">
            <label>Wake-on-LAN 网卡 MAC（选填，x86/工控板支持）</label>
            <input v-model="powerForm.wol_mac" placeholder="如 DC:A6:32:12:34:56" />
          </div>
        </div>

        <!-- 驱动 A：HTTP 智能插座 / 网络继电器 / 按键器 -->
        <div v-if="powerForm.driver === 'http_webhook'" class="pcm-section">
          <div class="form-row form-row-4">
            <div class="form-group">
              <label>HTTP 请求方法</label>
              <select v-model="powerForm.http_method">
                <option value="GET">GET</option>
                <option value="POST">POST</option>
                <option value="PUT">PUT</option>
              </select>
            </div>
            <div class="form-group" style="grid-column: span 3">
              <label>
                Bearer / API 鉴权令牌（选填，如 HomeAssistant Token）
                <em v-if="powerConfigTarget.hw_info?.power_control?.has_auth_token">（已存令牌，留空不改）</em>
              </label>
              <input v-model="powerForm.auth_token" type="password" placeholder="免鉴权局域网插座留空即可" />
            </div>
          </div>

          <div class="form-row" style="margin-top: 8px">
            <div class="form-group">
              <label>{{ powerForm.wiring_mode === 'physical_button' ? '短按开机/触发按键 URL *' : '上电开机 (Power ON) URL *' }}</label>
              <input v-model="powerForm.on_url" placeholder="http://192.168.138.50/cm?cmnd=Power%20On" />
            </div>
            <div class="form-group">
              <label>{{ powerForm.wiring_mode === 'physical_button' ? '长按强制关机按键 URL' : '断电关机 (Power OFF) URL *' }}</label>
              <input v-model="powerForm.off_url" placeholder="http://192.168.138.50/cm?cmnd=Power%20Off" />
            </div>
          </div>

          <div class="form-row" style="margin-top: 8px">
            <div class="form-group">
              <label>实体复位键 / 专用硬重启 URL（选填，留空自动按断电→延时→上电执行）</label>
              <input v-model="powerForm.cycle_url" placeholder="选填，如 http://192.168.138.51/button/reset/press" />
            </div>
            <div class="form-group">
              <label>状态探测 URL（选填，用于单次测试连接口连通性）</label>
              <input v-model="powerForm.status_url" placeholder="选填，如 http://192.168.138.50/cm?cmnd=Power" />
            </div>
          </div>

          <div v-if="powerForm.http_method !== 'GET'" class="form-row" style="margin-top: 8px">
            <div class="form-group">
              <label>上电 / 短按请求 JSON Body（选填）</label>
              <input v-model="powerForm.on_body" placeholder='如 {"entity_id": "switch.pi4_plug"}' />
            </div>
            <div class="form-group">
              <label>断电 / 长按请求 JSON Body（选填）</label>
              <input v-model="powerForm.off_body" placeholder='如 {"entity_id": "switch.pi4_plug"}' />
            </div>
          </div>
        </div>

        <!-- 驱动 B：USB 串口继电器 -->
        <div v-else-if="powerForm.driver === 'usb_serial_relay'" class="pcm-section">
          <div class="form-row form-row-4">
            <div class="form-group">
              <label>继电器串口号 *</label>
              <input v-model="powerForm.relay_port" placeholder="如 COM4 或 /dev/ttyUSB0" />
            </div>
            <div class="form-group">
              <label>波特率</label>
              <input v-model.number="powerForm.relay_baud" type="number" />
            </div>
            <div class="form-group">
              <label>指令编码</label>
              <select v-model="powerForm.payload_format">
                <option value="hex">HEX 十六进制 (LCUS-1 默认)</option>
                <option value="text">ASCII 文本指令 (AT/自定义)</option>
              </select>
            </div>
            <div class="form-group">
              <label>点按脉冲时长 (ms)</label>
              <input v-model.number="powerForm.pulse_short_ms" type="number" min="80" max="3000" />
            </div>
          </div>
          <div class="form-row" style="margin-top: 8px">
            <div class="form-group">
              <label>继电器吸合指令（上电 / 按下按键）*</label>
              <input v-model="powerForm.on_payload" placeholder="A0 01 01 A2" />
            </div>
            <div class="form-group">
              <label>继电器断开指令（断电 / 松开按键）*</label>
              <input v-model="powerForm.off_payload" placeholder="A0 01 00 A1" />
            </div>
          </div>
        </div>

        <!-- 驱动 C：辅助管理板 GPIO -->
        <div v-else-if="powerForm.driver === 'aux_gpio'" class="pcm-section">
          <div class="form-row form-row-4">
            <div class="form-group" style="grid-column: span 2">
              <label>执行 GPIO 控制的辅助管理板（选空则使用宿主机自身 GPIO）</label>
              <select v-model="powerForm.aux_board_id">
                <option :value="null">本机服务器自身本地 GPIO</option>
                <option
                  v-for="ob in boards.filter((x) => x.id !== powerConfigTarget?.id && x.conn_type === 'ssh')"
                  :key="ob.id"
                  :value="ob.id"
                >
                  #{{ ob.id }} {{ ob.name }} ({{ ob.host }} · {{ ob.status }})
                </option>
              </select>
            </div>
            <div class="form-group">
              <label>BCM GPIO 引脚号 *</label>
              <input v-model.number="powerForm.gpio_pin" type="number" min="0" max="63" />
            </div>
            <div class="form-group">
              <label>有效触发电平</label>
              <select v-model="powerForm.active_low">
                <option :value="false">高电平有效 (Active-High)</option>
                <option :value="true">低电平有效 (Active-Low / 拉低 RUN)</option>
              </select>
            </div>
          </div>
        </div>

        <!-- 驱动 D：自定义宿主机命令 / uhubctl -->
        <div v-else-if="powerForm.driver === 'custom_cmd'" class="pcm-section">
          <div class="form-row">
            <div class="form-group">
              <label>上电 / 开机命令 *</label>
              <input v-model="powerForm.on_cmd" placeholder="如 uhubctl -l 1-1 -p 2 -a on" />
            </div>
            <div class="form-group">
              <label>断电 / 关机命令 *</label>
              <input v-model="powerForm.off_cmd" placeholder="如 uhubctl -l 1-1 -p 2 -a off" />
            </div>
            <div class="form-group">
              <label>点按实体按键脉冲命令（选填）</label>
              <input v-model="powerForm.pulse_cmd" placeholder="选填，留空则按 开→延时→关 执行脉冲" />
            </div>
          </div>
        </div>

        <!-- 通用安全延时选项 -->
        <div v-if="powerForm.driver !== 'ssh_soft'" class="jump-toggle" style="margin-top: 10px; display: flex; gap: 18px; align-items: center; flex-wrap: wrap">
          <label>
            <input type="checkbox" v-model="powerForm.safe_shutdown_before_off" />
            断电前若 SSH 在线则先发送 <code>sync &amp;&amp; poweroff</code> 安全落盘（保护 SD 卡防掉电损坏）
          </label>
          <label style="display: inline-flex; align-items: center; gap: 6px">
            <span>硬重启断电放电间隔(秒):</span>
            <input v-model.number="powerForm.cycle_delay_sec" type="number" step="0.5" min="1" max="20" style="width: 68px; padding: 3px 6px" />
          </label>
        </div>

        <div
          v-if="powerModalMsg"
          class="pcp-feedback"
          :class="powerModalMsg.ok ? 'ok' : 'err'"
          style="margin-top: 10px"
        >
          {{ powerModalMsg.text }}
        </div>

        <div class="delete-buttons" style="margin-top: 14px">
          <button class="btn-cancel" @click="powerConfigTarget = null">取消</button>
          <button class="btn-sm btn-maint" :disabled="powerTesting || powerSaving" @click="handleTestPowerInterface">
            {{ powerTesting ? '测试中...' : '单次测试连接口' }}
          </button>
          <button class="btn-primary" :disabled="powerSaving" @click="savePowerConfigOnly(true)">
            {{ powerSaving ? '保存中...' : '保存开关接口配置' }}
          </button>
        </div>
      </div>
    </div>

    <!-- ===== 删除确认弹窗 ===== -->
    <div v-if="deleteTarget" class="modal-overlay" @click.self="deleteTarget = null">
      <div class="delete-modal">
        <h3>确认移除板卡</h3>
        <p>即将从维护池移除: <strong>{{ deleteTarget.name }}</strong> ({{ deleteTarget.host }})</p>
        <p class="hint">请输入当前管理员账号密码确认:</p>
        <input
          v-model="deletePassword"
          type="password"
          placeholder="输入密码确认"
          class="delete-input"
          @keyup.enter="confirmDelete"
        />
        <p v-if="deleteError" class="delete-error">{{ deleteError }}</p>
        <div class="delete-buttons">
          <button class="btn-cancel" @click="deleteTarget = null">取消</button>
          <button class="btn-danger" :disabled="!deletePassword" @click="confirmDelete">
            确认移除
          </button>
        </div>
      </div>
    </div>

    <!-- ===== 一键为开发板安装原生 GCC 编译环境弹窗（内置离线网线直连 SSH 隧道代理） ===== -->
    <div v-if="installGccTarget" class="modal-overlay" @click.self="installGccTarget = null">
      <div class="delete-modal" style="width: 520px; max-width: 94vw">
        <h3 style="color: var(--rvs-accent, #1b5e4a)">为板卡「{{ installGccTarget.name }}」一键安装原生 GCC</h3>
        <p style="line-height: 1.55">
          说明：当前服务器<strong>已自动启用同架构交叉编译兜底</strong>，无需安装即可直接运行单板与多板压测。
          若希望在开发板本地也装上原生 <code>gcc</code> 与 <code>libc6-dev</code>，可在此一键安装（即使板卡通过网线直连本机无外网，也会自动通过服务器 SSH 隧道代理下载）。
        </p>
        <p class="hint" style="margin-top: 8px">
          板卡用户 <code>{{ installGccTarget.username || 'pi' }}</code> 的 sudo 密码（免密 sudo 或 root 可留空）：
        </p>
        <input
          v-model="installGccSudoPass"
          type="password"
          placeholder="如 Ubuntu 系统请输入板卡用户的登录密码"
          class="delete-input"
          @keyup.enter="submitInstallBoardGcc"
        />
        <div
          v-if="installGccMsg"
          class="pcp-feedback"
          :class="installGccMsg.ok ? 'ok' : 'err'"
          style="margin-top: 8px; white-space: pre-wrap"
        >
          {{ installGccMsg.text }}
        </div>
        <div class="delete-buttons">
          <button class="btn-cancel" :disabled="installGccRunning" @click="installGccTarget = null">关闭</button>
          <button class="btn-primary" :disabled="installGccRunning" @click="submitInstallBoardGcc">
            {{ installGccRunning ? '正在通过 SSH 隧道安装 (约 20~60s)...' : '开始安装原生 GCC' }}
          </button>
        </div>
      </div>
    </div>

    <!-- ===== 零命令行一键配置 SSH 免密与唤醒连接向导弹窗 ===== -->
    <SshOneClickSetupModal
      v-model:open="showSshOneClickModal"
      :prefill="sshOneClickPrefill"
      @board-ready="handleSshBootstrapBoardReady"
    />
  </div>
</template>

<style scoped>
.card { background: #fff; border-radius: 4px; padding: 16px 18px; box-shadow: none; margin-bottom: 14px; border: 1px solid #cfd7e3; }

/* 顶部自动维护控制台（同步主题变量） */
.top-hero { background: #ffffff; border-top: 3px solid var(--rvs-accent); }
.hero-main { display: flex; justify-content: space-between; align-items: flex-start; gap: 16px; flex-wrap: wrap; }
.hero-main h2 { font-size: 17px; color: var(--rvs-text-main, #0f172a); margin-bottom: 5px; font-weight: 700; }
.hero-sub { font-size: 12.5px; color: #475569; display: flex; align-items: center; gap: 8px; }
.hero-sub code { background: #f1f5f9; border: 1px solid #cbd5e1; padding: 1px 5px; border-radius: 2px; font-size: 11.5px; color: #0f172a; font-family: 'Consolas', monospace; }

.pulse-dot { width: 8px; height: 8px; border-radius: 2px; background: var(--rvs-accent); flex-shrink: 0; }
.pulse-dot.paused { background: #94a3b8; }

.header-buttons { display: flex; gap: 6px; align-items: center; flex-wrap: wrap; }
.auto-refresh-toggle { font-size: 12px; color: #334155; display: flex; align-items: center; gap: 5px; cursor: pointer; margin-right: 4px; user-select: none; }
.btn-sync { background: var(--rvs-accent); color: #fff; border: 1px solid var(--rvs-accent); padding: 6px 13px; border-radius: 3px; font-size: 12.5px; font-weight: 600; cursor: pointer; }
.btn-sync:hover:not(:disabled) { background: var(--rvs-accent-hover); }
.btn-sync:disabled { opacity: 0.65; cursor: wait; }
.btn-oneclick-ssh {
  background: var(--rvs-accent-soft, #e8f4ef);
  color: var(--rvs-accent, #1b5e4a);
  border: 1px solid var(--rvs-accent, #1b5e4a);
  padding: 6px 12px;
  border-radius: 3px;
  font-size: 12.5px;
  font-weight: 700;
  cursor: pointer;
  transition: background 0.15s, color 0.15s;
}
.btn-oneclick-ssh:hover:not(:disabled) {
  background: var(--rvs-accent, #1b5e4a);
  color: #ffffff;
}
.btn-scan { background: var(--rvs-bg-sub, #f8fafc); color: var(--rvs-accent); border: 1px solid var(--rvs-border, #94a3b8); padding: 6px 12px; border-radius: 3px; font-size: 12.5px; font-weight: 600; cursor: pointer; }
.btn-scan:hover { background: var(--rvs-accent-soft, #eaf7f4); }
.btn-outline { background: #fff; color: #334155; border: 1px solid #cbd5e1; padding: 6px 12px; border-radius: 3px; font-size: 12.5px; cursor: pointer; }
.link-btn { text-decoration: none; display: inline-flex; align-items: center; }

.cluster-metrics { display: grid; grid-template-columns: repeat(4, 1fr); gap: 10px; margin-top: 14px; padding-top: 12px; border-top: 1px solid #e2e8f0; }
.cm-item { background: #f8fafc; border: 1px solid #d5dbe3; border-left: 3px solid #64748b; border-radius: 3px; padding: 8px 12px; display: flex; flex-direction: column; }
.cm-item.ok { border-left-color: #15803d; }
.cm-item.perf { border-left-color: #1d4ed8; }
.cm-item.busy { border-left-color: #b45309; }
.cm-val { font-size: 20px; font-weight: 700; color: #0f172a; line-height: 1.2; font-family: 'Consolas', monospace; }
.cm-item.ok .cm-val { color: #15803d; }
.cm-item.perf .cm-val { color: #1e3a8a; }
.cm-item.busy .cm-val { color: #b45309; }
.cm-lbl { font-size: 11.5px; color: #475569; margin-top: 2px; font-family: 'Consolas', 'Microsoft YaHei', sans-serif; }

.sync-banner { margin-top: 12px; background: #e8f5e9; color: #1b5e20; padding: 8px 14px; border-radius: 6px; font-size: 13px; border: 1px solid #c8e6c9; }
.error-banner { margin-top: 12px; background: #fdecea; color: #b71c1c; padding: 9px 14px; border-radius: 6px; font-size: 13px; border: 1px solid #f5c6cb; display: flex; justify-content: space-between; align-items: center; gap: 12px; flex-wrap: wrap; }
.btn-retry-once { background: #fff; color: #b71c1c; border: 1px solid #ef9a9a; padding: 4px 10px; border-radius: 5px; font-size: 12px; cursor: pointer; font-weight: 600; flex-shrink: 0; }
.conn-error-box { background: #fff5f5; border: 1px solid #feb2b2; border-radius: 7px; padding: 8px 11px; color: #c53030; font-size: 12px; line-height: 1.5; }
.ce-main { font-weight: 600; word-break: break-word; }
.ce-sub { font-size: 11px; color: #9b2c2c; margin-top: 2px; }

/* 手动添加与折叠高级项 */
.add-form { display: flex; flex-direction: column; gap: 12px; }
.add-form-head { display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 8px; }
.form-tip { font-size: 12px; color: #666; }
.form-row { display: grid; grid-template-columns: repeat(3, 1fr); gap: 12px; }
.form-row-4 { grid-template-columns: repeat(4, 1fr); }
.form-group { display: flex; flex-direction: column; gap: 4px; }
.form-group label { font-size: 12px; color: #555; }
.form-group input, .form-group select { padding: 8px 10px; border: 1px solid #d8dde6; border-radius: 6px; font-size: 13px; }

.advanced-drawer { border-top: 1px dashed #e2e6ee; padding-top: 8px; }
.drawer-toggle { background: none; border: none; color: #1565c0; font-size: 12px; cursor: pointer; padding: 4px 0; }
.advanced-body { margin-top: 10px; padding: 12px; background: #f8f9fc; border-radius: 8px; display: flex; flex-direction: column; gap: 10px; }
.jump-toggle label { font-size: 13px; color: #555; display: flex; align-items: center; gap: 6px; cursor: pointer; }
.jump-fields { background: #eef4ff; padding: 10px; border-radius: 6px; }
.remote-note { font-size: 12px; color: #1565c0; background: #e3f2fd; padding: 10px; border-radius: 6px; }
.form-submit-row { display: flex; justify-content: flex-end; }

/* 板卡矩阵 */
.board-grid { display: grid; grid-template-columns: repeat(2, 1fr); gap: 14px; }
.board-card { display: flex; flex-direction: column; gap: 9px; transition: border-color 0.15s; }
.locked-me-card { border-color: var(--rvs-accent); border-left: 3px solid var(--rvs-accent); box-shadow: none; }
.locked-other-card { border-color: #d97706; border-left: 3px solid #d97706; background: #fffdf9; }
.offline-card { opacity: 0.88; }

.board-header { display: flex; justify-content: space-between; align-items: center; gap: 8px; }
.title-left { display: flex; align-items: center; gap: 7px; flex-wrap: wrap; }
.board-name { font-size: 15px; font-weight: 700; color: var(--rvs-text-main); }
.board-id { font-size: 12px; color: #64748b; font-family: 'Consolas', monospace; }
.src-badge { font-size: 11px; padding: 1px 6px; border-radius: 2px; background: #f1f5f9; border: 1px solid #cbd5e1; color: #475569; }
.src-badge.ssh_config { background: var(--rvs-accent-soft, #eaf7f4); color: var(--rvs-accent); font-weight: 600; }
.src-badge.lan_scan,
.src-badge.usb_serial { background: #e0f2f1; color: #00695c; font-weight: 600; }

.status-right { display: flex; align-items: center; gap: 8px; flex-shrink: 0; }
.hb-time { font-size: 11px; color: #8c959f; font-family: 'Consolas', monospace; }
.board-status { font-size: 11.5px; padding: 2px 7px; border-radius: 2px; font-weight: 700; }
.status-online { background: #dcfce7; color: #166534; }
.status-offline { background: #fee2e2; color: #991b1b; }
.status-busy { background: #fef3c7; color: #92400e; }
.status-error { background: #fee2e2; color: #991b1b; }

.endpoint-bar { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.ssh-target { font-family: 'Consolas', monospace; font-size: 12px; background: #f3f5f8; color: #2c3e50; padding: 3px 8px; border-radius: 5px; }
.alias-tag { font-size: 11px; background: #f3e5f5; color: #6a1b9a; padding: 2px 7px; border-radius: 4px; font-family: 'Consolas', monospace; }
.jump-badge { font-size: 11px; background: #ede7f6; color: #5e35b1; padding: 2px 7px; border-radius: 4px; }

/* 精简硬件画像摘要行 */
.hw-specs-compact {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 8px;
  background: #f4f7fa;
  border: 1px solid #d8e0ea;
  border-radius: 3px;
  padding: 6px 10px;
}
.hwc-summary {
  font-size: 12.5px;
  font-weight: 600;
  color: #1f2937;
  font-family: 'Consolas', 'Microsoft YaHei', sans-serif;
}

/* 三格实时遥测仪表 */
.telemetry-grid { display: grid; grid-template-columns: repeat(3, 1fr); gap: 0; border-top: 1px solid #e2e8f0; border-bottom: 1px solid #e2e8f0; }
.tele-cell { background: transparent; border-right: 1px solid #e2e8f0; padding: 6px 10px; display: flex; flex-direction: column; gap: 2px; }
.tele-cell:last-child { border-right: none; }
.tele-label { font-size: 11px; color: #64748b; }
.tele-val { font-size: 13.5px; font-weight: 700; color: #1e293b; font-family: 'Consolas', monospace; }
.tele-cell.metric-ok .tele-val { color: #166534; }
.tele-cell.metric-warn .tele-val { color: #b45309; }
.tele-cell.metric-danger .tele-val { color: #b91c1c; }

/* 独占锁与静默状态横幅 */
.guard-strip { display: flex; justify-content: space-between; align-items: center; gap: 8px; padding: 4px 0; font-size: 12px; }
.guard-strip.locked { padding: 4px 8px; border-radius: 2px; background: #fffbeb; border-left: 2px solid #d97706; }
.guard-strip.halted { padding: 4px 8px; border-radius: 2px; background: #fef2f2; border-left: 2px solid #dc2626; }
.lock-text.me { color: #166534; font-weight: 600; }
.lock-text.other { color: #b45309; font-weight: 600; }
.lock-text.halted { color: #b91c1c; font-weight: 600; }
.lock-text.paused { color: #64748b; }
.lock-text.free { color: #64748b; }
.booking-pill { font-size: 11px; padding: 1px 6px; border-radius: 2px; white-space: nowrap; text-decoration: none; }
.booking-pill.ok { background: #dcfce7; color: #166534; }
.booking-pill.warn { background: #fef3c7; color: #92400e; }

/* 操作栏 */
.board-actions { display: flex; flex-wrap: wrap; gap: 5px; align-items: center; padding-top: 2px; }
.btn-sm { background: #f8fafc; border: 1px solid #cbd5e1; padding: 4px 9px; border-radius: 3px; font-size: 12px; cursor: pointer; color: #334155; }
.btn-sm:hover:not(:disabled) { background: #e6e8eb; }
.btn-sm:disabled { opacity: 0.5; cursor: not-allowed; }
.btn-lock { background: #eef6ff; color: #1565c0; border-color: #90caf9; font-weight: 600; }
.btn-unlock { background: #e8f5e9; color: #1b5e20; border-color: #a5d6a7; font-weight: 600; }
.btn-force-unlock { background: #fff3e0; color: #e65100; border-color: #ffb74d; font-weight: 600; }
.btn-terminal { background: var(--rvs-accent); color: #fff; text-decoration: none; border-color: var(--rvs-accent); }
.btn-terminal:hover { background: #2d2d52; }
.btn-maint { font-size: 11px; color: #2e7d32; border-color: #c8e6c9; background: #f9fdf9; }
.btn-maint.off { color: #888; border-color: #ddd; background: #f5f5f5; }
.btn-delete { color: #e74c3c; border-color: #f5b7b1; background: #fff; margin-left: auto; }

.exec-panel { margin-top: 4px; padding-top: 8px; border-top: 1px solid #e2e8f0; display: flex; flex-direction: column; }
.exec-btn-deck {
  background: #f8fafc;
  border: 1px solid #d5dde7;
  border-radius: 6px;
  padding: 8px 10px;
  display: flex;
  flex-direction: column;
  gap: 7px;
}
.ebd-top {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  padding-bottom: 5px;
  border-bottom: 1px solid #e6ecf2;
}
.ebd-title {
  font-size: 12px;
  font-weight: 700;
  color: var(--rvs-text-main, #1e293b);
}
.ebd-tools {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  flex-wrap: wrap;
}
.ebd-tool-btn {
  background: #ffffff;
  border: 1px solid #cbd5e1;
  color: #334155;
  border-radius: 4px;
  padding: 2px 8px;
  font-size: 11px;
  font-weight: 600;
  cursor: pointer;
}
.ebd-tool-btn:hover { border-color: var(--rvs-accent); color: var(--rvs-accent); }
.ebd-tool-btn.active { background: var(--rvs-accent-soft, #eaf3f0); border-color: var(--rvs-accent); color: var(--rvs-accent); }
.ebd-tool-btn.clear { color: #b91c1c; border-color: #fecaca; background: #fff5f5; }
.ebd-tool-link {
  font-size: 11px;
  font-weight: 700;
  color: var(--rvs-accent);
  text-decoration: none;
  padding: 2px 6px;
}
.ebd-tool-link:hover { text-decoration: underline; }

.ebd-group-row {
  display: flex;
  align-items: flex-start;
  gap: 8px;
}
.ebd-grp-lbl {
  font-size: 11px;
  font-weight: 700;
  color: #64748b;
  min-width: 62px;
  padding-top: 4px;
  flex-shrink: 0;
}
.ebd-pills {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}
.qb-pill {
  background: #ffffff;
  border: 1px solid #c7d3df;
  color: #1e293b;
  border-radius: 5px;
  padding: 4px 10px;
  font-size: 12px;
  font-weight: 600;
  cursor: pointer;
  transition: border-color 0.12s, background 0.12s, color 0.12s;
}
.qb-pill:hover:not(:disabled) {
  background: var(--rvs-accent-soft, #eaf4f0);
  border-color: var(--rvs-accent);
  color: var(--rvs-accent);
}
.qb-pill.maint {
  background: #f4f7f9;
}
.qb-pill.custom {
  border-style: dashed;
  padding-right: 22px;
}
.qb-pill:disabled {
  opacity: 0.55;
  cursor: wait;
}
.qb-custom-wrap {
  position: relative;
  display: inline-flex;
  align-items: center;
}
.qb-del {
  position: absolute;
  right: 4px;
  background: none;
  border: none;
  color: #94a3b8;
  font-size: 13px;
  line-height: 1;
  cursor: pointer;
  padding: 0 3px;
}
.qb-del:hover { color: #dc2626; }

.ebd-add-row {
  display: flex;
  gap: 6px;
  align-items: center;
  flex-wrap: wrap;
  padding-top: 4px;
  border-top: 1px dashed #dce4ec;
}
.ebd-inp {
  flex: 1;
  min-width: 150px;
  padding: 5px 8px;
  border: 1px solid #cbd5e1;
  border-radius: 4px;
  font-size: 12px;
  font-family: 'Consolas', 'Microsoft YaHei', sans-serif;
}
.ebd-inp.short {
  flex: 0 0 140px;
  min-width: 120px;
}

.term-output {
  position: relative;
  width: 100%;
  margin-top: 6px;
  background: #141824;
  color: #dbeafe;
  padding: 8px 10px;
  border-radius: 6px;
  font-size: 12px;
  font-family: 'Consolas', monospace;
  min-height: 70px;
  max-height: 240px;
  overflow-y: auto;
  display: flex;
  flex-direction: column;
  gap: 7px;
}
.term-entry {
  padding: 6px 8px;
  border-radius: 4px;
  background: rgba(30, 41, 59, 0.52);
  border-left: 2px solid #475569;
}
.term-entry.latest {
  background: rgba(30, 58, 95, 0.45);
  border-left: 3px solid #34d399;
}
.term-entry.running {
  border-left-color: #fbbf24;
}
.term-entry.err {
  border-left-color: #f87171;
  background: rgba(127, 29, 29, 0.25);
}
.te-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 8px;
  margin-bottom: 4px;
  font-size: 11.5px;
}
.te-cmd { color: #f8fafc; font-weight: 700; word-break: break-all; display: inline-flex; align-items: center; gap: 6px; flex-wrap: wrap; }
.te-label-tag {
  background: rgba(52, 211, 153, 0.18);
  color: #6ee7b7;
  border: 1px solid rgba(52, 211, 153, 0.35);
  border-radius: 3px;
  padding: 0 5px;
  font-size: 10.5px;
  font-weight: 700;
}
.te-prompt { color: #34d399; font-style: normal; }
.te-meta { color: #94a3b8; font-size: 10.5px; white-space: nowrap; }
.te-meta strong.ok { color: #34d399; }
.te-meta strong.err { color: #f87171; }
.te-out { margin: 0; white-space: pre-wrap; word-break: break-all; color: #cbd5e1; line-height: 1.45; }
.term-input { display: flex; align-items: center; gap: 6px; background: #1a2030; padding: 5px 10px; border-radius: 4px; margin-top: 2px; }
.term-input .prompt { color: #0f0; font-weight: bold; font-family: 'Consolas', monospace; }
.term-input input { flex: 1; background: transparent; border: none; color: #fff; font-family: 'Consolas', monospace; font-size: 13px; outline: none; padding: 4px 0; }
.term-input .btn-sm { background: #333; color: #0f0; border: 1px solid #555; }

.btn-primary { background: var(--rvs-accent); color: #fff; border: none; padding: 8px 18px; border-radius: var(--rvs-radius, 6px); cursor: pointer; font-size: 13px; font-weight: 600; }
.loading, .empty { text-align: center; padding: 44px 20px; color: #888; }
.empty-actions { display: flex; justify-content: center; gap: 12px; margin-top: 14px; }
.board-desc { font-size: 12px; color: #777; }

/* 扫描弹窗 */
.modal-overlay { position: fixed; inset: 0; background: rgba(0, 0, 0, 0.45); display: flex; justify-content: center; align-items: center; z-index: 300; }
.scan-modal { background: #fff; padding: 20px 22px; border-radius: 4px; border: 1px solid #94a3b8; width: 760px; max-width: 94vw; max-height: 82vh; overflow-y: auto; box-shadow: none; }
.scan-head { display: flex; justify-content: space-between; align-items: flex-start; margin-bottom: 16px; gap: 12px; }
.scan-head h3 { margin-bottom: 4px; }
.scan-head p { font-size: 12px; color: #666; }
.scan-list { display: flex; flex-direction: column; gap: 10px; margin-bottom: 16px; }
.scan-item { border: 1px solid #e5e9f0; border-radius: 8px; padding: 12px 14px; display: flex; justify-content: space-between; align-items: center; gap: 12px; flex-wrap: wrap; background: #fafbfd; }
.scan-top { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; margin-bottom: 4px; }
.scan-ip { font-family: 'Consolas', monospace; font-size: 14px; color: #1a1a2e; }
.vendor-tag { font-size: 11px; padding: 1px 7px; border-radius: 4px; background: #eef0f4; color: #444; }
.vendor-tag.rpi { background: #fce4ec; color: #c2185b; font-weight: 600; }
.iface-tag, .mac-tag { font-size: 11px; color: #666; background: #fff; border: 1px solid #e1e4e8; padding: 1px 6px; border-radius: 4px; }
.key-tag { font-size: 11px; background: #e8f5e9; color: #1b5e20; padding: 1px 6px; border-radius: 4px; }
.scan-banner { font-family: 'Consolas', monospace; font-size: 11px; color: #7f8c8d; }
.scan-managed { font-size: 12px; font-weight: 600; color: #27ae60; }
.scan-adopt-form { display: flex; gap: 6px; align-items: center; flex-wrap: wrap; }
.inp-sm { width: 120px; padding: 5px 8px; border: 1px solid #ccc; border-radius: 5px; font-size: 12px; }
.inp-xs { width: 76px; padding: 5px 8px; border: 1px solid #ccc; border-radius: 5px; font-size: 12px; }
.btn-adopt { background: var(--rvs-accent); color: #fff; border: none; padding: 6px 12px; border-radius: 5px; font-size: 12px; font-weight: 600; cursor: pointer; }
.btn-adopt:hover:not(:disabled) { background: var(--rvs-accent-hover); }

.disc-summary-bar {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  padding: 8px 12px;
  background: var(--rvs-bg-sub, #f5f8f6);
  border: 1px solid var(--rvs-border, #cfd9d5);
  border-radius: 5px;
  font-size: 12px;
  color: #334155;
  margin-bottom: 10px;
}
.disc-ifaces-tip {
  margin-left: auto;
  color: var(--rvs-accent);
  font-weight: 600;
  cursor: help;
}
.disc-tabs {
  display: flex;
  gap: 16px;
  border-bottom: 1px solid var(--rvs-border, #cfd9d5);
  margin-bottom: 12px;
}
.disc-tabs button {
  background: none;
  border: none;
  border-bottom: 2px solid transparent;
  padding: 7px 2px;
  font-size: 13px;
  font-weight: 600;
  color: #64748b;
  cursor: pointer;
}
.disc-tabs button.active {
  color: var(--rvs-accent);
  border-bottom-color: var(--rvs-accent);
}
.compact-empty {
  padding: 24px 14px;
  font-size: 12.5px;
}
.scan-exp-btn {
  background: none;
  border: none;
  color: #64748b;
  font-size: 12px;
  cursor: pointer;
  padding: 1px 5px;
  border-radius: 3px;
}
.scan-exp-btn:hover {
  background: var(--rvs-accent-soft, #eaf7f4);
  color: var(--rvs-accent);
}
.scan-detail-line {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  margin-top: 4px;
  font-size: 11.5px;
  color: #526660;
}
.sys-serial-fold {
  border-top: 1px dashed var(--rvs-border, #cfd9d5);
  padding-top: 8px;
  margin-bottom: 8px;
}

.delete-modal { background: #fff; padding: 22px 24px; border-radius: 4px; border: 1px solid #94a3b8; width: 420px; box-shadow: none; }
.delete-modal h3 { margin-bottom: 10px; color: #c0392b; }
.delete-modal p { margin-bottom: 8px; font-size: 13px; color: #555; }
.delete-input { width: 100%; padding: 9px 12px; border: 1px solid #ddd; border-radius: 6px; font-size: 14px; margin: 8px 0; }
.delete-error { color: #e74c3c; font-size: 13px; }
.delete-buttons { display: flex; gap: 10px; justify-content: flex-end; margin-top: 12px; }
.btn-cancel { background: #f0f0f0; border: 1px solid #ddd; padding: 7px 16px; border-radius: 6px; cursor: pointer; }
.btn-danger { background: #e74c3c; color: #fff; border: none; padding: 7px 16px; border-radius: 6px; cursor: pointer; font-weight: 600; }

/* ===== 远程电源与物理开关按键面板 ===== */
.btn-power-toggle {
  border-color: #b7d7c8;
  background: #f2faf6;
  color: #1c5848;
  font-weight: 600;
}
.btn-power-toggle.active {
  background: #1e6f5c;
  border-color: #1e6f5c;
  color: #ffffff;
}
.power-ctl-panel {
  margin-top: 10px;
  padding: 10px 12px;
  background: #f7fbf9;
  border: 1px solid #cde2d8;
  border-left: 3.5px solid #1e6f5c;
  border-radius: 7px;
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.pcp-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 8px;
}
.pcp-left {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}
.pcp-title {
  font-size: 12.8px;
  color: #0f172a;
}
.pcp-drv-badge {
  font-size: 11.4px;
  font-weight: 600;
  padding: 2px 7px;
  border-radius: 4px;
  background: #e2e8f0;
  color: #334155;
}
.pcp-drv-badge.hw {
  background: #dff3ea;
  border: 1px solid #9bd0bc;
  color: #165645;
}
.pcp-cfg-btn {
  background: #ffffff;
  border: 1px solid #94b8aa;
  color: #195847;
  font-size: 12px;
  font-weight: 600;
  padding: 3px 10px;
  border-radius: 5px;
  cursor: pointer;
}
.pcp-cfg-btn:hover {
  background: #eaf6f1;
}
.pcp-btn-row {
  display: flex;
  flex-wrap: wrap;
  gap: 7px;
}
.pcp-btn {
  border: 1px solid #cbd5e1;
  background: #ffffff;
  color: #1e293b;
  font-size: 12.2px;
  font-weight: 600;
  padding: 5px 10px;
  border-radius: 5px;
  cursor: pointer;
}
.pcp-btn:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}
.pcp-btn.on {
  border-color: #8cc9b0;
  background: #ecfdf5;
  color: #0f5132;
}
.pcp-btn.pulse {
  border-color: #93c5fd;
  background: #eff6ff;
  color: #1e40af;
}
.pcp-btn.cycle {
  border-color: #fcd34d;
  background: #fffbeb;
  color: #92400e;
}
.pcp-btn.off {
  border-color: #fca5a5;
  background: #fef2f2;
  color: #991b1b;
}
.pcp-hint {
  font-size: 11.8px;
  color: #475569;
  line-height: 1.45;
}
.pcp-feedback {
  font-size: 12px;
  font-weight: 600;
  padding: 6px 9px;
  border-radius: 5px;
}
.pcp-feedback.ok {
  background: #e8f7f0;
  border: 1px solid #9ad3bb;
  color: #14533e;
}
.pcp-feedback.err {
  background: #fef2f2;
  border: 1px solid #f5b5b5;
  color: #991b1b;
}
.power-cfg-modal {
  max-width: 780px;
}
.pcm-preset-box {
  background: #f4faf7;
  border: 1px solid #cce2d8;
  border-radius: 6px;
  padding: 9px 12px;
}
.pcm-row-inline {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}
.pcm-lbl {
  font-size: 12.5px;
  font-weight: 700;
  color: #164e3f;
}
.pcm-sel {
  flex: 1;
  min-width: 240px;
  padding: 6px 8px;
  border: 1px solid #b8d4c8;
  border-radius: 5px;
  font-size: 12.5px;
}
.pcm-tip-banner {
  margin-top: 7px;
  font-size: 12px;
  color: #1e463a;
  line-height: 1.45;
}
.pcm-section {
  margin-top: 10px;
  padding: 10px 12px;
  background: #f8fafc;
  border: 1px solid #e2e8f0;
  border-radius: 6px;
}

@media (max-width: 900px) {
  .board-grid, .form-row-4 { grid-template-columns: 1fr; }
  .cluster-metrics { grid-template-columns: repeat(2, 1fr); }
}
</style>
