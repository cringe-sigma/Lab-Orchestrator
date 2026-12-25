<script setup lang="ts">
import { computed, reactive, ref, watch } from 'vue'
import {
  boardApi,
  type BoardData,
  type LanDeviceCandidate,
  type LocalSerialCandidate,
} from '../api/client'

export interface SshSetupPrefill {
  board_id?: number | null
  name?: string
  host?: string
  port?: number
  username?: string
}

const props = defineProps<{
  open: boolean
  prefill?: SshSetupPrefill | null
}>()

const emit = defineEmits<{
  (e: 'update:open', val: boolean): void
  (e: 'board-ready', board: BoardData): void
}>()

const activeTab = ref<'ssh_key' | 'serial_wake' | 'sdcard_prep'>('ssh_key')
const statusLoading = ref(false)
const scanning = ref(false)
const runningBootstrap = ref(false)
const runningSerialWake = ref(false)
const runningSdPrep = ref(false)
const showJumpFold = ref(false)
const errorMsg = ref('')
const successMsg = ref('')

const hasLocalKey = ref(false)
const localKeyPreview = ref('')
const sshConfigPath = ref('~/.ssh/config')
const userPresets = ref<Array<{ key: string; label: string; username: string; hint: string }>>([
  { key: 'rpi', label: 'Raspberry Pi (树莓派)', username: 'pi', hint: '旧版默认密码 raspberry；Bookworm 为烧录时设定账号' },
  { key: 'orangepi', label: 'Orange Pi (香橙派)', username: 'orangepi', hint: '常见默认密码 orangepi' },
  { key: 'jetson', label: 'NVIDIA Jetson', username: 'nvidia', hint: '常见账号 nvidia / ubuntu' },
  { key: 'ubuntu', label: 'Ubuntu / Armbian', username: 'ubuntu', hint: '常见初始账号 ubuntu' },
  { key: 'radxa', label: 'Radxa (瑞莎)', username: 'radxa', hint: '常见默认账号密码 radxa / radxa' },
  { key: 'root', label: 'Milk-V / 通用 root', username: 'root', hint: '通用嵌入式 root 账号' },
])
const removableVols = ref<
  Array<{ drive: string; volume_name: string; size_mb: number; ssh_enabled: boolean; has_userconf: boolean }>
>([])

const discoveredSsh = ref<LanDeviceCandidate[]>([])
const discoveredSerial = ref<LocalSerialCandidate[]>([])

const form = reactive({
  board_id: null as number | null,
  name: '',
  host: '',
  port: 22,
  username: 'pi',
  ssh_password: '',
  ssh_alias: '',
  install_pubkey: true,
  write_ssh_config: true,
  clear_password_after_key: true,
  auto_install_gcc: false,
  jump_host: '',
  jump_port: 22,
  jump_username: '',
  jump_password: '',
})

const serialForm = reactive({
  serial_port: '',
  serial_baud: 115200,
  username: 'pi',
  password: '',
})

const serialResult = ref<{
  ok: boolean
  detected_ips: string[]
  primary_ip: string
  message: string
  transcript: string
} | null>(null)

const sdForm = reactive({
  drive: '',
  create_userconf: false,
  username: 'pi',
  password: '',
})

const bootstrapSteps = ref<
  Array<{ step: string; title: string; status: 'ok' | 'warn' | 'error'; detail: string }>
>([])
const readyBoard = ref<BoardData | null>(null)

const activePresetHint = computed(() => {
  const hit = userPresets.value.find((p) => p.username === form.username.trim())
  return hit?.hint || '输入该开发板当前系统的登录用户名与初始密码，平台将自动完成免密密钥生成、部署与验证'
})

async function loadStatusAndQuickScan() {
  statusLoading.value = true
  errorMsg.value = ''
  try {
    const res = await boardApi.sshSetupStatus()
    hasLocalKey.value = res.data.has_local_key
    localKeyPreview.value = res.data.pub_key_preview || ''
    sshConfigPath.value = res.data.ssh_config_path || '~/.ssh/config'
    if (res.data.user_presets?.length) {
      userPresets.value = res.data.user_presets
    }
    removableVols.value = res.data.removable_boot_volumes || []
    if (removableVols.value.length > 0 && !sdForm.drive) {
      sdForm.drive = removableVols.value[0].drive
    }
  } catch {
    // non-fatal
  } finally {
    statusLoading.value = false
  }

  // 读取后台已感知候选（快速无阻塞）
  try {
    const snap = await boardApi.autoDetected()
    discoveredSsh.value = snap.data.unmanaged_ssh || []
    discoveredSerial.value = snap.data.unmanaged_usb_serial || []
    if (!serialForm.serial_port && discoveredSerial.value.length > 0) {
      serialForm.serial_port = discoveredSerial.value[0].device
      serialForm.serial_baud = discoveredSerial.value[0].suggested_baud || 115200
    }
  } catch {}
}

async function handleActiveScan() {
  scanning.value = true
  errorMsg.value = ''
  try {
    const [discRes, stRes] = await Promise.all([
      boardApi.discoverLocal(false, true),
      boardApi.sshSetupStatus(),
    ])
    discoveredSsh.value = discRes.data.ssh_devices || []
    discoveredSerial.value = (discRes.data.serial_ports || []).filter((s) => s.category === 'usb_board')
    removableVols.value = stRes.data.removable_boot_volumes || []
    if (!serialForm.serial_port && discoveredSerial.value.length > 0) {
      serialForm.serial_port = discoveredSerial.value[0].device
    }
    if (!sdForm.drive && removableVols.value.length > 0) {
      sdForm.drive = removableVols.value[0].drive
    }
    if (!form.host && discoveredSsh.value.length > 0) {
      const unmanaged = discoveredSsh.value.find((d) => !d.already_managed) || discoveredSsh.value[0]
      pickDiscoveredSshCandidate(unmanaged)
    }
  } catch (err: any) {
    errorMsg.value = err.response?.data?.detail || err.message || '扫描本机网口与串口设备失败'
  } finally {
    scanning.value = false
  }
}

function pickDiscoveredSshCandidate(dev: LanDeviceCandidate) {
  form.board_id = null
  form.host = dev.ip
  form.port = dev.port || 22
  form.username = dev.suggested_user || 'pi'
  form.name = dev.hostname
    ? dev.hostname.replace('.local', '')
    : dev.vendor.includes('Raspberry')
      ? `RPi-${dev.ip.split('.').pop()}`
      : `Board-${dev.ip.split('.').pop()}`
  bootstrapSteps.value = []
  readyBoard.value = null
}

function applyPrefill(pf: SshSetupPrefill | null | undefined) {
  bootstrapSteps.value = []
  readyBoard.value = null
  errorMsg.value = ''
  successMsg.value = ''
  serialResult.value = null
  if (pf) {
    form.board_id = pf.board_id ?? null
    form.name = pf.name || ''
    form.host = pf.host || ''
    form.port = pf.port || 22
    form.username = pf.username || 'pi'
    form.ssh_password = ''
    form.ssh_alias = ''
    activeTab.value = 'ssh_key'
  }
}

watch(
  () => props.open,
  (isOpen) => {
    if (isOpen) {
      applyPrefill(props.prefill)
      loadStatusAndQuickScan()
    }
  },
)

async function handleRunSshBootstrap() {
  errorMsg.value = ''
  successMsg.value = ''
  bootstrapSteps.value = []
  readyBoard.value = null
  if (!form.host.trim()) {
    errorMsg.value = '请先填写或从上方点击选择开发板的 IP 地址'
    return
  }
  runningBootstrap.value = true
  try {
    const res = await boardApi.sshBootstrap({
      board_id: form.board_id,
      name: form.name.trim(),
      host: form.host.trim(),
      port: Number(form.port) || 22,
      username: form.username.trim() || 'pi',
      ssh_password: form.ssh_password,
      ssh_alias: form.ssh_alias.trim(),
      install_pubkey: form.install_pubkey,
      write_ssh_config: form.write_ssh_config,
      clear_password_after_key: form.clear_password_after_key,
      auto_install_gcc: form.auto_install_gcc,
      jump_host: showJumpFold.value ? form.jump_host.trim() : '',
      jump_port: Number(form.jump_port) || 22,
      jump_username: showJumpFold.value ? form.jump_username.trim() : '',
      jump_password: showJumpFold.value ? form.jump_password : '',
    })
    bootstrapSteps.value = res.data.steps || []
    readyBoard.value = res.data.board
    successMsg.value = res.data.passwordless_verified
      ? `已完成免密 SSH 公钥部署与 ~/.ssh/config 配置（别名: ${res.data.ssh_alias}），开发板「${res.data.board.name}」已在线纳管！`
      : `开发板「${res.data.board.name}」已完成 SSH 连接验证并纳管上线！`
    emit('board-ready', res.data.board)
  } catch (err: any) {
    errorMsg.value = err.response?.data?.detail || err.message || '一键配置 SSH 连接失败'
  } finally {
    runningBootstrap.value = false
  }
}

async function handleRunSerialWakeSsh() {
  errorMsg.value = ''
  serialResult.value = null
  if (!serialForm.serial_port.trim()) {
    errorMsg.value = '请先选择或输入 USB 转串口设备号（如 COM3）'
    return
  }
  runningSerialWake.value = true
  try {
    const res = await boardApi.serialEnableSsh({
      serial_port: serialForm.serial_port.trim(),
      serial_baud: Number(serialForm.serial_baud) || 115200,
      username: serialForm.username.trim() || 'pi',
      password: serialForm.password,
    })
    serialResult.value = res.data
  } catch (err: any) {
    errorMsg.value = err.response?.data?.detail || err.message || '通过串口开启板端 SSH 失败'
  } finally {
    runningSerialWake.value = false
  }
}

function adoptIpFromSerialToSshTab(ip: string) {
  form.host = ip
  form.port = 22
  form.username = serialForm.username || 'pi'
  form.ssh_password = serialForm.password || form.ssh_password
  if (!form.name) {
    form.name = `Board-${ip.split('.').pop()}`
  }
  activeTab.value = 'ssh_key'
}

async function handleRunSdcardPrep() {
  errorMsg.value = ''
  successMsg.value = ''
  if (!sdForm.drive) {
    errorMsg.value = '当前未检测到可移动开发板启动分区，请确认 TF/SD 读卡器已插入本机'
    return
  }
  if (sdForm.create_userconf && (!sdForm.username.trim() || !sdForm.password)) {
    errorMsg.value = '勾选创建初始 SSH 账号 (userconf.txt) 时，请填写初始用户名和密码'
    return
  }
  runningSdPrep.value = true
  try {
    const res = await boardApi.sdcardEnableSsh({
      drive: sdForm.drive,
      create_userconf: sdForm.create_userconf,
      username: sdForm.username.trim(),
      password: sdForm.password,
    })
    successMsg.value = res.data.message
    await loadStatusAndQuickScan()
  } catch (err: any) {
    errorMsg.value = err.response?.data?.detail || err.message || '写入启动卡 SSH 标记失败'
  } finally {
    runningSdPrep.value = false
  }
}
</script>

<template>
  <div v-if="open" class="socs-mask" @click.self="emit('update:open', false)">
    <div class="socs-modal">
      <div class="socs-head">
        <div>
          <h3>⚡ 零命令行一键配置开发板 SSH 免密与纳管连接</h3>
          <p>
            从未配过 SSH 也没关系：网站自动在电脑本机生成密钥、注入开发板
            <code>authorized_keys</code>、写入 <code>~/.ssh/config</code> 并采集硬件缓存拓扑上线
          </p>
        </div>
        <div class="socs-head-acts">
          <button
            type="button"
            class="socs-scan-btn"
            :disabled="scanning"
            @click="handleActiveScan"
          >
            {{ scanning ? '正在扫描网口与串口...' : '↻ 扫描本机板卡与读卡器' }}
          </button>
          <button type="button" class="socs-close" @click="emit('update:open', false)">✕</button>
        </div>
      </div>

      <!-- 本机 SSH 密钥状态摘要条 -->
      <div class="socs-key-strip">
        <span class="sks-dot" :class="{ ok: hasLocalKey }"></span>
        <span v-if="statusLoading">正在检测电脑本机 SSH 密钥状态...</span>
        <span v-else-if="hasLocalKey">
          本机已有可用 SSH 公钥：<code>{{ localKeyPreview }}</code>（点击下方按钮将自动下发至开发板实现免密秒连）
        </span>
        <span v-else>
          电脑本机尚未生成过 SSH 密钥——<strong>无需手工敲 <code>ssh-keygen</code></strong>，点击下方「一键自动配置」时后台会自动生成 Ed25519 安全密钥对。
        </span>
      </div>

      <!-- 三种未配过 SSH 的场景切换 -->
      <div class="socs-tabs">
        <button
          type="button"
          :class="{ active: activeTab === 'ssh_key' }"
          @click="activeTab = 'ssh_key'"
        >
          1. 网线 / Wi-Fi 已连好 · 一键配免密 SSH 并纳管（最常用）
        </button>
        <button
          type="button"
          :class="{ active: activeTab === 'serial_wake' }"
          @click="activeTab = 'serial_wake'"
        >
          2. 板子没开 SSH 或不知 IP · 通过 USB 串口一键开启
        </button>
        <button
          type="button"
          :class="{ active: activeTab === 'sdcard_prep' }"
          @click="activeTab = 'sdcard_prep'"
        >
          3. 刚烧完 TF/SD 卡未开机 · 读卡器离线预置 SSH
        </button>
      </div>

      <div v-if="errorMsg" class="socs-alert err">{{ errorMsg }}</div>
      <div v-if="successMsg" class="socs-alert ok">{{ successMsg }}</div>

      <!-- ==================== 场景 1：网线 / Wi-Fi 一键配免密 SSH ==================== -->
      <div v-if="activeTab === 'ssh_key'" class="socs-body">
        <!-- 若扫描发现了局域网在线 SSH 板卡，提供一键点选胶囊 -->
        <div v-if="discoveredSsh.length > 0" class="socs-quick-strip">
          <span class="sqs-lbl">点选已扫到的网口设备：</span>
          <button
            v-for="dev in discoveredSsh"
            :key="`${dev.ip}:${dev.port}`"
            type="button"
            class="sqs-pill"
            :class="{ active: form.host === dev.ip && form.port === dev.port }"
            @click="pickDiscoveredSshCandidate(dev)"
          >
            <strong>{{ dev.hostname || dev.ip }}</strong>
            <small>{{ dev.vendor }}{{ dev.already_managed ? ' · 已在库' : '' }}</small>
          </button>
        </div>

        <!-- 常见开发板初始用户名一键快填 -->
        <div class="socs-quick-strip">
          <span class="sqs-lbl">常见开发板默认用户名：</span>
          <button
            v-for="up in userPresets"
            :key="up.key"
            type="button"
            class="sqs-user-chip"
            :class="{ active: form.username === up.username }"
            :title="up.hint"
            @click="form.username = up.username"
          >
            {{ up.label }} (<code>{{ up.username }}</code>)
          </button>
        </div>

        <div class="socs-grid-4">
          <label class="socs-field">
            <span>开发板 IP / 主机名 *</span>
            <input v-model="form.host" placeholder="如 192.168.138.42 或 raspberrypi.local" />
          </label>
          <label class="socs-field narrow">
            <span>SSH 端口</span>
            <input v-model.number="form.port" type="number" min="1" max="65535" />
          </label>
          <label class="socs-field">
            <span>登录用户名 *</span>
            <input v-model="form.username" placeholder="如 pi / orangepi / ubuntu / root" />
          </label>
          <label class="socs-field">
            <span>初始登录密码（仅首次配免密使用）</span>
            <input
              v-model="form.ssh_password"
              type="password"
              placeholder="输入板卡当前密码（已免密可留空）"
              @keydown.enter.prevent="handleRunSshBootstrap"
            />
          </label>
        </div>

        <div class="socs-grid-2">
          <label class="socs-field">
            <span>平台显示名称（留空则自动读取板端 hostname）</span>
            <input v-model="form.name" placeholder="如 Pi4-Node2 / OrangePi5-A76" />
          </label>
          <label class="socs-field">
            <span>写入本机 <code>~/.ssh/config</code> 的快捷别名（可选）</span>
            <input v-model="form.ssh_alias" placeholder="留空自动生成，配好后终端可直接 ssh <别名>" />
          </label>
        </div>

        <p class="socs-hint-line">{{ activePresetHint }}</p>

        <div class="socs-checks">
          <label class="socs-chk">
            <input v-model="form.install_pubkey" type="checkbox" />
            <span>自动生成/部署本机 SSH 公钥至开发板 <code>~/.ssh/authorized_keys</code>（免敲 <code>ssh-copy-id</code>）</span>
          </label>
          <label class="socs-chk">
            <input v-model="form.write_ssh_config" type="checkbox" />
            <span>自动写入服务器本机 <code>{{ sshConfigPath }}</code> 永久免密配置</span>
          </label>
          <label class="socs-chk">
            <input v-model="form.clear_password_after_key" type="checkbox" />
            <span>免密公钥验证通过后不在数据库留存明文密码（更安全）</span>
          </label>
          <label class="socs-chk">
            <input v-model="form.auto_install_gcc" type="checkbox" />
            <span>若检测到板端未装 <code>gcc</code> 编译器，自动执行 <code>apt-get install gcc</code></span>
          </label>
        </div>

        <!-- 可选跳板机折叠 -->
        <div class="socs-jump-wrap">
          <button type="button" class="socs-fold-btn" @click="showJumpFold = !showJumpFold">
            {{ showJumpFold ? '▾ 收起跳板机设置' : '▸ 高级：该开发板需要经过跳板机 (Jump Host) 访问？' }}
          </button>
          <div v-if="showJumpFold" class="socs-grid-4" style="margin-top: 7px">
            <label class="socs-field">
              <span>跳板机 IP</span>
              <input v-model="form.jump_host" placeholder="10.65.80.1" />
            </label>
            <label class="socs-field narrow">
              <span>跳板端口</span>
              <input v-model.number="form.jump_port" type="number" />
            </label>
            <label class="socs-field">
              <span>跳板用户名</span>
              <input v-model="form.jump_username" placeholder="root" />
            </label>
            <label class="socs-field">
              <span>跳板密码</span>
              <input v-model="form.jump_password" type="password" placeholder="免密可留空" />
            </label>
          </div>
        </div>

        <div class="socs-submit-bar">
          <button
            type="button"
            class="socs-primary-btn"
            :disabled="runningBootstrap"
            @click="handleRunSshBootstrap"
          >
            {{ runningBootstrap ? '正在自动配置密钥、验证免密并采集硬件拓扑...' : '⚡ 一键自动配置 SSH 免密并连接上线' }}
          </button>
        </div>

        <!-- 5 步执行流水回执 -->
        <div v-if="bootstrapSteps.length > 0" class="socs-steps-box">
          <div v-for="st in bootstrapSteps" :key="st.step" class="ssb-row" :class="st.status">
            <span class="ssb-icon">
              {{ st.status === 'ok' ? '✓' : st.status === 'warn' ? '!' : '✕' }}
            </span>
            <div class="ssb-text">
              <strong>{{ st.title }}</strong>
              <span>{{ st.detail }}</span>
            </div>
          </div>
        </div>
      </div>

      <!-- ==================== 场景 2：通过 USB 串口一键开启板端 SSH 并提取 IP ==================== -->
      <div v-else-if="activeTab === 'serial_wake'" class="socs-body">
        <p class="socs-scene-desc">
          适用场景：开发板刚装好系统，<strong>尚未开启板端 <code>ssh</code> 服务或不知道它的局域网 IP</strong>，但你已用一根
          <strong>USB 转 TTL 串口线（CH340 / CP2102 / FTDI / 板载调试 USB）</strong>连接到了这台电脑。
        </p>

        <div v-if="discoveredSerial.length > 0" class="socs-quick-strip">
          <span class="sqs-lbl">已检测到的 USB 串口：</span>
          <button
            v-for="sp in discoveredSerial"
            :key="sp.device"
            type="button"
            class="sqs-pill"
            :class="{ active: serialForm.serial_port === sp.device }"
            @click="serialForm.serial_port = sp.device; serialForm.serial_baud = sp.suggested_baud || 115200"
          >
            <strong>{{ sp.device }}</strong>
            <small>{{ sp.chip_vendor }} · {{ sp.board_hint }}</small>
          </button>
        </div>

        <div class="socs-grid-4">
          <label class="socs-field">
            <span>本机串口号 *</span>
            <input v-model="serialForm.serial_port" placeholder="如 COM3 或 /dev/ttyUSB0" />
          </label>
          <label class="socs-field narrow">
            <span>波特率</span>
            <select v-model.number="serialForm.serial_baud">
              <option :value="115200">115200</option>
              <option :value="1500000">1500000 (RK3588)</option>
              <option :value="921600">921600</option>
              <option :value="57600">57600</option>
            </select>
          </label>
          <label class="socs-field">
            <span>板端登录用户名</span>
            <input v-model="serialForm.username" placeholder="如 pi / orangepi / root" />
          </label>
          <label class="socs-field">
            <span>板端登录/sudo 密码</span>
            <input v-model="serialForm.password" type="password" placeholder="用于串口自动登录并启动 sshd" />
          </label>
        </div>

        <div class="socs-submit-bar">
          <button
            type="button"
            class="socs-primary-btn"
            :disabled="runningSerialWake"
            @click="handleRunSerialWakeSsh"
          >
            {{ runningSerialWake ? '正在通过串口唤醒终端并启动板端 sshd...' : '🔌 通过串口自动开启板端 SSH 并获取 IP' }}
          </button>
        </div>

        <div v-if="serialResult" class="socs-serial-res">
          <div class="socs-alert" :class="serialResult.ok ? 'ok' : 'err'">
            <strong>{{ serialResult.message }}</strong>
            <div v-if="serialResult.detected_ips.length > 0" class="ssr-ip-btns">
              <button
                v-for="ip in serialResult.detected_ips"
                :key="ip"
                type="button"
                class="socs-primary-btn sm"
                @click="adoptIpFromSerialToSshTab(ip)"
              >
                使用 {{ ip }} 继续一键配好免密 SSH →
              </button>
            </div>
          </div>
          <pre class="ssr-log">{{ serialResult.transcript }}</pre>
        </div>
      </div>

      <!-- ==================== 场景 3：TF / SD 启动卡读卡器离线预置开启 SSH ==================== -->
      <div v-else class="socs-body">
        <p class="socs-scene-desc">
          适用场景：开发板既没显示器也没串口线，<strong>刚在电脑上用读卡器烧录完树莓派 / Armbian 系统镜像</strong>。只需在启动分区写入
          <code>ssh</code> 标记文件（新版树莓派 Bookworm 还可同时生成加密初始账号 <code>userconf.txt</code>），插回板子通电即自动开启 SSH！
        </p>

        <div v-if="removableVols.length === 0" class="socs-empty-sd">
          当前未在本机检测到插入的开发板 TF/SD 可移动启动盘（<code>bootfs</code> / <code>boot</code>）。
          将烧录好镜像的读卡器重新插拔后，点击右上角「↻ 扫描本机板卡与读卡器」即可识别。
        </div>

        <template v-else>
          <div class="socs-quick-strip">
            <span class="sqs-lbl">已识别启动卡分区：</span>
            <button
              v-for="v in removableVols"
              :key="v.drive"
              type="button"
              class="sqs-pill"
              :class="{ active: sdForm.drive === v.drive }"
              @click="sdForm.drive = v.drive"
            >
              <strong>{{ v.drive }} ({{ v.volume_name }})</strong>
              <small>{{ v.size_mb }} MB · {{ v.ssh_enabled ? '✓ 已含 ssh 标记' : '未启用 ssh' }}</small>
            </button>
          </div>

          <label class="socs-chk" style="margin-top: 6px">
            <input v-model="sdForm.create_userconf" type="checkbox" />
            <span>同时生成初始 SSH 登录账号文件 <code>userconf.txt</code>（树莓派 OS Bookworm 新镜像必选，采用 SHA-512 安全哈希）</span>
          </label>

          <div v-if="sdForm.create_userconf" class="socs-grid-2" style="margin-top: 8px">
            <label class="socs-field">
              <span>设定初始 SSH 用户名 *</span>
              <input v-model="sdForm.username" placeholder="如 pi" />
            </label>
            <label class="socs-field">
              <span>设定初始 SSH 密码 *</span>
              <input v-model="sdForm.password" type="password" placeholder="插卡开机后即可用此密码一键配免密" />
            </label>
          </div>

          <div class="socs-submit-bar">
            <button
              type="button"
              class="socs-primary-btn"
              :disabled="runningSdPrep"
              @click="handleRunSdcardPrep"
            >
              {{ runningSdPrep ? '正在写入启动分区...' : `💾 一键在启动卡 (${sdForm.drive}) 开启 SSH 自启` }}
            </button>
          </div>
        </template>
      </div>
    </div>
  </div>
</template>

<style scoped>
.socs-mask {
  position: fixed;
  inset: 0;
  background: rgba(15, 23, 42, 0.52);
  display: flex;
  align-items: center;
  justify-content: center;
  z-index: 1150;
  padding: 16px;
}
.socs-modal {
  width: min(880px, 96vw);
  max-height: 90vh;
  overflow-y: auto;
  background: #ffffff;
  border: 1px solid #cbd5e1;
  border-top: 3px solid var(--rvs-accent, #1e6f5c);
  border-radius: 6px;
  padding: 16px 18px;
  box-shadow: 0 18px 42px rgba(15, 23, 42, 0.22);
}
.socs-head {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  gap: 12px;
  margin-bottom: 10px;
}
.socs-head h3 {
  margin: 0 0 4px 0;
  font-size: 16px;
  color: #0f172a;
}
.socs-head p {
  margin: 0;
  font-size: 12px;
  color: #475569;
}
.socs-head code,
.socs-key-strip code,
.socs-chk code {
  font-family: 'Consolas', monospace;
  background: #eef2f6;
  padding: 1px 5px;
  border-radius: 3px;
  font-size: 11.2px;
  color: #1e293b;
}
.socs-head-acts {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  flex-shrink: 0;
}
.socs-scan-btn {
  padding: 5px 10px;
  font-size: 11.8px;
  font-weight: 700;
  background: #eef6f3;
  border: 1px solid #b5d6c8;
  color: var(--rvs-accent, #1e6f5c);
  border-radius: 4px;
  cursor: pointer;
}
.socs-close {
  border: 1px solid #cbd5e1;
  background: #f8fafc;
  color: #475569;
  border-radius: 4px;
  padding: 4px 9px;
  cursor: pointer;
  font-weight: 700;
}
.socs-key-strip {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 7px 11px;
  background: #f4f8f6;
  border: 1px solid #cde2d9;
  border-radius: 4px;
  font-size: 11.8px;
  color: #1e293b;
  margin-bottom: 10px;
}
.sks-dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: #d97706;
  flex-shrink: 0;
}
.sks-dot.ok {
  background: #16a34a;
}
.socs-tabs {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin-bottom: 11px;
  border-bottom: 1px solid #e2e8f0;
  padding-bottom: 8px;
}
.socs-tabs button {
  padding: 6px 11px;
  font-size: 12px;
  font-weight: 700;
  border: 1px solid #cbd5e1;
  border-radius: 4px;
  background: #f8fafc;
  color: #334155;
  cursor: pointer;
}
.socs-tabs button.active {
  background: var(--rvs-accent, #1e6f5c);
  border-color: var(--rvs-accent, #1e6f5c);
  color: #ffffff;
}
.socs-alert {
  padding: 8px 11px;
  border-radius: 4px;
  font-size: 12px;
  margin-bottom: 10px;
}
.socs-alert.err {
  background: #fef2f2;
  border: 1px solid #fecaca;
  color: #991b1b;
}
.socs-alert.ok {
  background: #ecfdf5;
  border: 1px solid #a7f3d0;
  color: #065f46;
}
.socs-body {
  display: flex;
  flex-direction: column;
  gap: 9px;
}
.socs-quick-strip {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
}
.sqs-lbl {
  font-size: 11.5px;
  font-weight: 700;
  color: #475569;
}
.sqs-pill {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 3px 9px;
  border: 1px solid #cbd5e1;
  border-radius: 4px;
  background: #f8fafc;
  cursor: pointer;
  font-size: 11.5px;
  color: #0f172a;
}
.sqs-pill.active {
  border-color: var(--rvs-accent, #1e6f5c);
  background: #eaf4f0;
  color: var(--rvs-accent, #1e6f5c);
}
.sqs-pill small {
  color: #64748b;
  font-size: 10.8px;
}
.sqs-user-chip {
  padding: 2px 8px;
  font-size: 11.2px;
  border: 1px solid #cbd5e1;
  border-radius: 3px;
  background: #ffffff;
  color: #334155;
  cursor: pointer;
}
.sqs-user-chip.active {
  background: #eaf4f0;
  border-color: var(--rvs-accent, #1e6f5c);
  color: var(--rvs-accent, #1e6f5c);
  font-weight: 700;
}
.socs-grid-4 {
  display: grid;
  grid-template-columns: 1.35fr 88px 1fr 1.25fr;
  gap: 9px;
}
.socs-grid-2 {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 9px;
}
@media (max-width: 720px) {
  .socs-grid-4,
  .socs-grid-2 {
    grid-template-columns: 1fr;
  }
}
.socs-field {
  display: flex;
  flex-direction: column;
  gap: 4px;
}
.socs-field span {
  font-size: 11.5px;
  font-weight: 700;
  color: #334155;
}
.socs-field input,
.socs-field select {
  padding: 6px 8px;
  border: 1px solid #cbd5e1;
  border-radius: 4px;
  font-size: 12.2px;
  color: #0f172a;
  background: #ffffff;
}
.socs-hint-line {
  margin: 0;
  font-size: 11.3px;
  color: #64748b;
}
.socs-checks {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(320px, 1fr));
  gap: 5px 12px;
  padding: 8px 10px;
  background: #f8fafc;
  border: 1px solid #e2e8f0;
  border-radius: 4px;
}
.socs-chk {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: 11.6px;
  color: #1e293b;
  cursor: pointer;
}
.socs-fold-btn {
  border: none;
  background: transparent;
  color: var(--rvs-accent, #1e6f5c);
  font-size: 11.5px;
  font-weight: 700;
  padding: 0;
  cursor: pointer;
}
.socs-submit-bar {
  display: flex;
  justify-content: flex-end;
  margin-top: 2px;
}
.socs-primary-btn {
  padding: 8px 16px;
  font-size: 12.5px;
  font-weight: 700;
  background: var(--rvs-accent, #1e6f5c);
  color: #ffffff;
  border: 1px solid var(--rvs-accent, #1e6f5c);
  border-radius: 4px;
  cursor: pointer;
}
.socs-primary-btn.sm {
  padding: 5px 11px;
  font-size: 11.8px;
}
.socs-primary-btn:disabled {
  opacity: 0.65;
  cursor: wait;
}
.socs-steps-box {
  display: flex;
  flex-direction: column;
  gap: 6px;
  padding: 9px 11px;
  background: #f8fafc;
  border: 1px solid #dbe3ec;
  border-radius: 4px;
}
.ssb-row {
  display: flex;
  align-items: flex-start;
  gap: 8px;
  font-size: 11.8px;
}
.ssb-icon {
  width: 18px;
  height: 18px;
  border-radius: 50%;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  font-size: 11px;
  font-weight: 800;
  flex-shrink: 0;
  margin-top: 1px;
}
.ssb-row.ok .ssb-icon {
  background: #dcfce7;
  color: #166534;
}
.ssb-row.warn .ssb-icon {
  background: #fef3c7;
  color: #92400e;
}
.ssb-row.error .ssb-icon {
  background: #fee2e2;
  color: #991b1b;
}
.ssb-text {
  display: flex;
  flex-direction: column;
  gap: 1px;
}
.ssb-text strong {
  color: #0f172a;
}
.ssb-text span {
  color: #475569;
}
.socs-scene-desc {
  margin: 0;
  font-size: 12px;
  color: #334155;
  line-height: 1.55;
  background: #f8fafc;
  padding: 8px 10px;
  border-left: 3px solid var(--rvs-accent, #1e6f5c);
  border-radius: 3px;
}
.ssr-ip-btns {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin-top: 7px;
}
.ssr-log {
  margin: 0;
  max-height: 180px;
  overflow-y: auto;
  padding: 8px 10px;
  background: #0f172a;
  color: #e2e8f0;
  border-radius: 4px;
  font-family: 'Consolas', monospace;
  font-size: 11.2px;
  white-space: pre-wrap;
}
.socs-empty-sd {
  padding: 14px;
  background: #f8fafc;
  border: 1px dashed #cbd5e1;
  border-radius: 4px;
  font-size: 12px;
  color: #475569;
}
</style>
