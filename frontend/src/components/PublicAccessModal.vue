<script setup lang="ts">
import { computed, onUnmounted, reactive, ref, watch } from 'vue'
import { systemApi, type PublicAccessInfo, type PublicTunnelStatus } from '../api/client'
import { encodeQrMatrix } from '../utils/qrSvg'

const props = defineProps<{
  open: boolean
}>()

const emit = defineEmits<{
  (e: 'update:open', val: boolean): void
}>()

const activeTab = ref<'direct' | 'tunnel'>('direct')
const loading = ref(false)
const actionBusy = ref(false)
const errMsg = ref('')
const saveOkMsg = ref('')
const info = ref<PublicAccessInfo | null>(null)
const selectedQrUrl = ref('')
const copiedText = ref('')
let pollTimer: number | null = null

const form = reactive({
  mode: 'cloudflare_quick',
  custom_domain_url: '',
  cf_token: '',
  vps_host: '',
  vps_user: 'root',
  vps_ssh_port: 22,
  vps_remote_port: 8088,
})

function syncFormFromTunnel(t: PublicTunnelStatus | null | undefined) {
  if (!t?.config) return
  form.mode = t.config.mode || 'cloudflare_quick'
  form.custom_domain_url = t.config.custom_domain_url || ''
  form.vps_host = t.config.vps_host || ''
  form.vps_user = t.config.vps_user || 'root'
  form.vps_ssh_port = t.config.vps_ssh_port || 22
  form.vps_remote_port = t.config.vps_remote_port || 8088
}

function stopPoll() {
  if (pollTimer !== null) {
    window.clearInterval(pollTimer)
    pollTimer = null
  }
}

function ensurePollIfStarting(t: PublicTunnelStatus | null | undefined) {
  if (props.open && t?.enabled && (!t.public_url || t.state === 'starting')) {
    if (pollTimer === null) {
      pollTimer = window.setInterval(() => {
        fetchAccessInfo(true)
      }, 2500)
    }
  } else {
    stopPoll()
  }
}

async function fetchAccessInfo(silent = false) {
  if (!silent) loading.value = true
  errMsg.value = ''
  try {
    const res = await systemApi.accessEndpoints(8088)
    const prevPrimary = info.value?.primary_qr_url
    info.value = res.data
    if (!selectedQrUrl.value || selectedQrUrl.value === prevPrimary) {
      selectedQrUrl.value = res.data.primary_qr_url || ''
    }
    if (!silent) {
      syncFormFromTunnel(res.data.tunnel)
    }
    ensurePollIfStarting(res.data.tunnel)
  } catch (err: any) {
    if (!silent) {
      errMsg.value = err.response?.data?.detail || err.message || '获取本机网络与公网隧道状态失败'
    }
  } finally {
    if (!silent) loading.value = false
  }
}

watch(
  () => props.open,
  (v) => {
    if (v) {
      saveOkMsg.value = ''
      fetchAccessInfo(false)
    } else {
      stopPoll()
    }
  },
)

onUnmounted(() => stopPoll())

const tunnel = computed(() => info.value?.tunnel || null)

const qrMatrix = computed(() => {
  if (!selectedQrUrl.value) return null
  return encodeQrMatrix(selectedQrUrl.value)
})

async function handleToggleTunnel() {
  if (!tunnel.value) return
  actionBusy.value = true
  errMsg.value = ''
  try {
    await systemApi.configureTunnel({ enabled: !tunnel.value.enabled })
    await fetchAccessInfo(false)
  } catch (err: any) {
    errMsg.value = err.response?.data?.detail || err.message || '切换隧道开关失败'
  } finally {
    actionBusy.value = false
  }
}

async function handleRestartTunnel() {
  actionBusy.value = true
  errMsg.value = ''
  try {
    await systemApi.restartTunnel()
    await fetchAccessInfo(false)
  } catch (err: any) {
    errMsg.value = err.response?.data?.detail || err.message || '重连公网隧道失败'
  } finally {
    actionBusy.value = false
  }
}

async function handleSaveTunnelConfig() {
  actionBusy.value = true
  errMsg.value = ''
  saveOkMsg.value = ''
  try {
    await systemApi.configureTunnel({
      enabled: true,
      mode: form.mode,
      custom_domain_url: form.custom_domain_url,
      cf_token: form.cf_token || undefined,
      vps_host: form.vps_host,
      vps_user: form.vps_user,
      vps_ssh_port: Number(form.vps_ssh_port) || 22,
      vps_remote_port: Number(form.vps_remote_port) || 8088,
    })
    form.cf_token = ''
    await fetchAccessInfo(false)
    saveOkMsg.value = '公网隧道配置已保存并在后台生效'
    activeTab.value = 'direct'
  } catch (err: any) {
    errMsg.value = err.response?.data?.detail || err.message || '保存隧道配置失败'
  } finally {
    actionBusy.value = false
  }
}

function copyStr(txt: string, tag: string) {
  navigator.clipboard?.writeText(txt).catch(() => {})
  copiedText.value = tag
  setTimeout(() => {
    if (copiedText.value === tag) copiedText.value = ''
  }, 2000)
}
</script>

<template>
  <div v-if="open" class="pam-mask" @click.self="emit('update:open', false)">
    <div class="pam-modal">
      <div class="pam-head">
        <div>
          <h3>本机服务器跨平台 / 校外公网接入中心（免装 ZeroTier · 已内置公网 HTTPS 守护）</h3>
          <p>其他电脑、平板、手机只需打开浏览器输入网址或扫码即可连入（单端口 8088 已开启 IPv4+IPv6 双栈、GZip 加速与断线自愈）</p>
        </div>
        <button type="button" class="pam-close" @click="emit('update:open', false)">✕</button>
      </div>

      <!-- 顶部实时公网隧道控制栏 -->
      <div v-if="tunnel" class="pam-live-bar" :class="tunnel.state">
        <div class="plb-left">
          <span class="plb-dot" :class="tunnel.state"></span>
          <div class="plb-meta">
            <strong v-if="tunnel.state === 'running' && tunnel.public_url">
              校外公网 HTTPS 隧道已就绪（{{ (tunnel.transport_protocol || 'quic').toUpperCase() }} 直连边缘 · 防 502 自动保活<template v-if="tunnel.last_health_latency_ms"> · 边缘RTT {{ tunnel.last_health_latency_ms }}ms</template>）
            </strong>
            <strong v-else-if="tunnel.enabled && tunnel.state === 'starting'">
              正在自动建立校外公网加密隧道（约需 3~8 秒）...
            </strong>
            <strong v-else-if="!tunnel.enabled">
              内置公网隧道当前已暂停（仅开放局域网 / 原生 IPv6 直连）
            </strong>
            <strong v-else>
              公网隧道重连中：{{ tunnel.last_error || '正在尝试自动恢复' }}
            </strong>
            <code v-if="tunnel.public_url" class="plb-url">{{ tunnel.public_url }}</code>
          </div>
        </div>
        <div class="plb-actions">
          <button
            v-if="tunnel.public_url"
            type="button"
            class="btn-plb primary"
            @click="copyStr(tunnel.public_url, 'live_tunnel')"
          >
            {{ copiedText === 'live_tunnel' ? '已复制公网网址' : '复制公网 HTTPS 网址' }}
          </button>
          <button
            type="button"
            class="btn-plb"
            :disabled="actionBusy"
            @click="handleRestartTunnel"
          >
            {{ actionBusy ? '处理中...' : '重连 / 刷新隧道' }}
          </button>
          <button
            type="button"
            class="btn-plb"
            :disabled="actionBusy"
            @click="handleToggleTunnel"
          >
            {{ tunnel.enabled ? '暂停公网隧道' : '开启公网隧道' }}
          </button>
        </div>
      </div>

      <div v-if="saveOkMsg" class="pam-ok">{{ saveOkMsg }}</div>
      <div v-if="errMsg" class="pam-err">{{ errMsg }}</div>

      <div class="pam-tabs">
        <button
          type="button"
          :class="{ active: activeTab === 'direct' }"
          @click="activeTab = 'direct'"
        >
          1. 已就绪公网 / 局域网网址与手机扫码
        </button>
        <button
          type="button"
          :class="{ active: activeTab === 'tunnel' }"
          @click="activeTab = 'tunnel'"
        >
          2. 升级绑定永久固定域名 / 自有云服务器（网页直配 · 免敲命令）
        </button>
      </div>

      <div v-if="loading" class="pam-loading">正在探测本机网卡与内置公网 HTTPS 隧道状态...</div>

      <template v-else-if="info">
        <!-- Tab 1: 已就绪公网隧道 + 双栈直连与二维码 -->
        <div v-if="activeTab === 'direct'" class="pam-direct-grid">
          <div class="pam-ep-list">
            <div
              v-for="ep in info.endpoints"
              :key="ep.url"
              class="pam-ep-card"
              :class="{
                active: selectedQrUrl === ep.url,
                https_tunnel: ep.scope === 'public_https_tunnel',
                ipv6: ep.scope === 'public_ipv6',
              }"
              @click="selectedQrUrl = ep.url"
            >
              <div class="pec-top">
                <span class="pec-badge" :class="ep.scope">{{ ep.badge }}</span>
                <span class="pec-label">{{ ep.label }}</span>
                <button
                  type="button"
                  class="btn-copy"
                  @click.stop="copyStr(ep.url, ep.url)"
                >
                  {{ copiedText === ep.url ? '已复制' : '复制链接' }}
                </button>
              </div>
              <code class="pec-url">{{ ep.url }}</code>
              <p class="pec-note">{{ ep.note }}</p>
            </div>
          </div>

          <!-- 右侧离线 SVG 二维码 -->
          <div class="pam-qr-box">
            <span class="pqr-title">手机 4G/5G / 平板扫码直连</span>
            <div v-if="qrMatrix" class="pqr-svg-wrap">
              <svg
                :viewBox="`0 0 ${qrMatrix.length + 8} ${qrMatrix.length + 8}`"
                shape-rendering="crispEdges"
                class="pqr-svg"
              >
                <rect width="100%" height="100%" fill="#ffffff" />
                <template v-for="(row, rIdx) in qrMatrix" :key="rIdx">
                  <template v-for="(cell, cIdx) in row" :key="cIdx">
                    <rect
                      v-if="cell"
                      :x="cIdx + 4"
                      :y="rIdx + 4"
                      width="1"
                      height="1"
                      fill="#1f2a36"
                    />
                  </template>
                </template>
              </svg>
            </div>
            <code class="pqr-url">{{ selectedQrUrl }}</code>
            <p class="pqr-tip">
              默认二维码已绑定<strong>最新公网 HTTPS 隧道</strong>：手机用 4G/5G 流量或 Wi-Fi 直接扫码即可。<br />
              <strong>电脑开着 VPN 报 ERR_CONNECTION_CLOSED？</strong>
              ① 部分 VPN 机场节点开启了「审计规则」拦截免费穿透域名，或分流规则对陌生后缀处理异常——在 Clash / Mihomo 分流规则中加入 <code>DOMAIN-SUFFIX,trycloudflare.com,DIRECT</code>（或切换无审计的香港/日本节点）即可直通；② 隧道重启后旧随机子域名会立即断连报 <code>ERR_CONNECTION_CLOSED</code>，请务必复制上方当前最新网址。
            </p>
          </div>
        </div>

        <!-- Tab 2: 网页可视化切换固定域名或自有云服务器 -->
        <div v-else class="pam-config-wrap">
          <div class="pam-form-card">
            <h4>内置后台公网隧道引擎设置（保存后随服务器自动常驻与重连）</h4>
            <div class="pfc-radios">
              <label class="pfc-radio" :class="{ active: form.mode === 'cloudflare_quick' }">
                <input v-model="form.mode" type="radio" value="cloudflare_quick" />
                <div>
                  <strong>免注册即开即用公网 HTTPS 隧道（Cloudflare Quick Tunnel · 当前默认）</strong>
                  <span>零账号配置自动穿透校园网，本机不重启期间网址恒定；重启服务会分配新子域名。</span>
                </div>
              </label>

              <label class="pfc-radio" :class="{ active: form.mode === 'cloudflare_token' }">
                <input v-model="form.mode" type="radio" value="cloudflare_token" />
                <div>
                  <strong>永久固定自定义 HTTPS 域名（Cloudflare Named Tunnel Token）</strong>
                  <span>在 Cloudflare Zero Trust 免费创建一条 Tunnel 指向 <code>http://127.0.0.1:8088</code>，把 Token 填在下方，重启电脑后网址也永久不变。</span>
                </div>
              </label>

              <label class="pfc-radio" :class="{ active: form.mode === 'ssh_reverse' }">
                <input v-model="form.mode" type="radio" value="ssh_reverse" />
                <div>
                  <strong>自有国内云服务器 SSH 反向隧道（阿里云 / 腾讯云轻量服务器）</strong>
                  <span>使用本机自带 OpenSSH 自动将云服务器端口反向映射至本机 8088（需云服务器配置免密公钥且开启 <code>GatewayPorts yes</code>）。</span>
                </div>
              </label>

              <label class="pfc-radio" :class="{ active: form.mode === 'localhost_run' }">
                <input v-model="form.mode" type="radio" value="localhost_run" />
                <div>
                  <strong>备用免注册 OpenSSH 公网 HTTPS 隧道（localhost.run）</strong>
                  <span>当 Cloudflare 匿名配额限流或边缘节点受阻时自动启用，基于直连 SSH 端口转发生成免配置公网 HTTPS 网址。</span>
                </div>
              </label>

              <label class="pfc-radio" :class="{ active: form.mode === 'pinggy_443' }">
                <input v-model="form.mode" type="radio" value="pinggy_443" />
                <div>
                  <strong>备用 443 端口穿透公网 HTTPS 隧道（Pinggy.io over Port 443）</strong>
                  <span>当校园网同时封锁 UDP 与外部 22 端口时，走标准 HTTPS 443 端口建立公网加密隧道。</span>
                </div>
              </label>
            </div>

            <div v-if="form.mode === 'cloudflare_token'" class="pfc-fields">
              <label>
                <span>绑定的完整公网域名（用于生成扫码二维码，如 https://lab.yourdomain.com）</span>
                <input
                  v-model="form.custom_domain_url"
                  type="text"
                  placeholder="https://lab.example.com"
                />
              </label>
              <label>
                <span>
                  Cloudflare Tunnel Token
                  <em v-if="tunnel?.config?.has_cf_token">（已保存加密 Token，留空保持不变）</em>
                </span>
                <input
                  v-model="form.cf_token"
                  type="password"
                  placeholder="粘贴 eyJhIjoi... 开头的 Tunnel Token"
                />
              </label>
            </div>

            <div v-if="form.mode === 'ssh_reverse'" class="pfc-fields grid2">
              <label>
                <span>云服务器公网 IP 或域名</span>
                <input v-model="form.vps_host" type="text" placeholder="如 121.4.xx.xx" />
              </label>
              <label>
                <span>SSH 登录用户名</span>
                <input v-model="form.vps_user" type="text" placeholder="root" />
              </label>
              <label>
                <span>云服务器 SSH 端口</span>
                <input v-model.number="form.vps_ssh_port" type="number" />
              </label>
              <label>
                <span>对外暴露的远程 Web 端口</span>
                <input v-model.number="form.vps_remote_port" type="number" />
              </label>
            </div>

            <div class="pfc-submit-row">
              <button
                type="button"
                class="btn-save-tunnel"
                :disabled="actionBusy"
                @click="handleSaveTunnelConfig"
              >
                {{ actionBusy ? '正在保存并重连隧道...' : '保存并在后台立即生效' }}
              </button>
            </div>
          </div>

          <details class="pam-more-guides">
            <summary>查看更多国内第三方穿透参考命令（cpolar / FRP / 教育网 IPv6 ddns-go）</summary>
            <div class="pam-tunnel-list">
              <div v-for="gd in info.tunnel_guides" :key="gd.id" class="pam-guide-card">
                <div class="pgc-head">
                  <div>
                    <strong>{{ gd.title }}</strong>
                    <p>{{ gd.summary }}</p>
                  </div>
                  <button
                    type="button"
                    class="btn-copy"
                    @click="copyStr(gd.commands.filter((x) => !x.startsWith('#')).join('\n'), gd.id)"
                  >
                    {{ copiedText === gd.id ? '已复制命令' : '复制命令' }}
                  </button>
                </div>
                <pre class="pgc-pre">{{ gd.commands.join('\n') }}</pre>
              </div>
            </div>
          </details>
        </div>
      </template>
    </div>
  </div>
</template>

<style scoped>
.pam-mask {
  position: fixed;
  inset: 0;
  background: rgba(24, 34, 46, 0.52);
  display: flex;
  justify-content: center;
  align-items: center;
  z-index: 980;
}
.pam-modal {
  background: #fcfdfd;
  border: 1px solid #b5c3d0;
  border-top: 3px solid var(--rvs-accent);
  border-radius: 4px;
  width: 940px;
  max-width: 95vw;
  max-height: 89vh;
  overflow-y: auto;
  padding: 16px 20px;
  color: #1f2a36;
}
.pam-head {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  gap: 12px;
  margin-bottom: 10px;
}
.pam-head h3 {
  font-size: 15.5px;
  color: #1f2a36;
  margin-bottom: 3px;
}
.pam-head p {
  font-size: 12px;
  color: #566473;
}
.pam-close {
  background: none;
  border: none;
  font-size: 17px;
  color: #64748b;
  cursor: pointer;
}

.pam-live-bar {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
  padding: 9px 12px;
  border-radius: 3px;
  border: 1px solid #c9d7e0;
  background: #f3f7fa;
  margin-bottom: 10px;
}
.pam-live-bar.running {
  background: #ecf5f2;
  border-color: #a9cfc3;
}
.plb-left {
  display: flex;
  align-items: center;
  gap: 9px;
  min-width: 0;
}
.plb-dot {
  width: 9px;
  height: 9px;
  border-radius: 50%;
  background: #8a99a8;
  flex-shrink: 0;
}
.plb-dot.running {
  background: #2f7a66;
}
.plb-dot.starting {
  background: #b58131;
}
.plb-dot.error {
  background: #a84936;
}
.plb-meta {
  display: flex;
  flex-direction: column;
  gap: 2px;
}
.plb-meta strong {
  font-size: 12.2px;
  color: #1e352f;
}
.plb-url {
  font-family: 'Consolas', monospace;
  font-size: 12.5px;
  font-weight: 700;
  color: #214e42;
  word-break: break-all;
}
.plb-actions {
  display: flex;
  gap: 6px;
  flex-wrap: wrap;
}
.btn-plb {
  background: #ffffff;
  border: 1px solid #b8c7d4;
  color: #2c3e50;
  padding: 4px 10px;
  border-radius: 2px;
  font-size: 11.5px;
  font-weight: 600;
  cursor: pointer;
}
.btn-plb.primary {
  background: #2f6b5c;
  border-color: #2f6b5c;
  color: #ffffff;
}
.btn-plb:disabled {
  opacity: 0.6;
  cursor: not-allowed;
}

.pam-ok {
  padding: 7px 11px;
  background: #ebf4f1;
  border: 1px solid #b3d4ca;
  color: #24574a;
  border-radius: 2px;
  font-size: 12px;
  margin-bottom: 9px;
}
.pam-err {
  padding: 8px 11px;
  background: #f8ece9;
  border: 1px solid #dfb9b0;
  color: #8f3d2b;
  border-radius: 2px;
  font-size: 12px;
  margin-bottom: 9px;
}

.pam-tabs {
  display: flex;
  gap: 6px;
  flex-wrap: wrap;
  margin-bottom: 12px;
  padding-bottom: 8px;
  border-bottom: 1px solid #dde4ec;
}
.pam-tabs button {
  background: #f3f6f8;
  border: 1px solid #c7d2dc;
  color: #3b4a59;
  padding: 6px 12px;
  border-radius: 2px;
  font-size: 12px;
  font-weight: 600;
  cursor: pointer;
}
.pam-tabs button.active {
  background: var(--rvs-accent);
  border-color: var(--rvs-accent);
  color: #ffffff;
}
.pam-loading {
  padding: 20px;
  font-size: 12.5px;
  color: #566473;
}
.pam-direct-grid {
  display: grid;
  grid-template-columns: 1.45fr 250px;
  gap: 14px;
  align-items: start;
}
@media (max-width: 820px) {
  .pam-direct-grid {
    grid-template-columns: 1fr;
  }
}
.pam-ep-list {
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.pam-ep-card {
  background: #ffffff;
  border: 1px solid #d2dce5;
  border-radius: 3px;
  padding: 9px 11px;
  cursor: pointer;
}
.pam-ep-card.active {
  border-color: var(--rvs-accent);
  border-left: 3px solid var(--rvs-accent);
  background: #f6fafc;
}
.pam-ep-card.https_tunnel.active,
.pam-ep-card.ipv6.active {
  border-color: #2f6b5c;
  border-left: 3px solid #2f6b5c;
  background: #f2f9f6;
}
.pec-top {
  display: flex;
  align-items: center;
  gap: 7px;
  margin-bottom: 5px;
}
.pec-badge {
  font-size: 10.5px;
  font-weight: 700;
  padding: 1px 6px;
  border-radius: 2px;
  background: #e5eef3;
  color: var(--rvs-accent);
}
.pec-badge.public_https_tunnel {
  background: #2f6b5c;
  color: #ffffff;
}
.pec-badge.public_ipv6 {
  background: #e7f3ef;
  color: #29594d;
}
.pec-label {
  font-size: 11.5px;
  color: #566473;
  font-weight: 600;
}
.btn-copy {
  margin-left: auto;
  background: #f3f6f8;
  border: 1px solid #c3cfd9;
  color: var(--rvs-accent);
  font-size: 11px;
  font-weight: 700;
  padding: 2px 8px;
  border-radius: 2px;
  cursor: pointer;
}
.btn-copy:hover {
  background: var(--rvs-accent);
  border-color: var(--rvs-accent);
  color: #ffffff;
}
.pec-url {
  display: block;
  font-family: 'Consolas', monospace;
  font-size: 12.5px;
  font-weight: 700;
  color: #1f2a36;
  background: #f4f7f9;
  padding: 4px 7px;
  border-radius: 2px;
  word-break: break-all;
}
.pec-note {
  margin-top: 4px;
  font-size: 11px;
  color: #566473;
  line-height: 1.45;
}

.pam-qr-box {
  background: #ffffff;
  border: 1px solid #d2dce5;
  border-radius: 3px;
  padding: 11px;
  display: flex;
  flex-direction: column;
  align-items: center;
  text-align: center;
}
.pqr-title {
  font-size: 12px;
  font-weight: 700;
  color: #1f2a36;
  margin-bottom: 8px;
}
.pqr-svg-wrap {
  width: 180px;
  height: 180px;
  border: 1px solid #dde4ec;
  padding: 4px;
  background: #ffffff;
}
.pqr-svg {
  width: 100%;
  height: 100%;
  display: block;
}
.pqr-url {
  margin-top: 7px;
  font-family: 'Consolas', monospace;
  font-size: 10.5px;
  color: var(--rvs-accent);
  word-break: break-all;
}
.pqr-tip {
  margin-top: 6px;
  font-size: 11px;
  color: #566473;
  line-height: 1.5;
  text-align: left;
}

.pam-config-wrap {
  display: flex;
  flex-direction: column;
  gap: 12px;
}
.pam-form-card {
  background: #ffffff;
  border: 1px solid #d2dce5;
  border-radius: 3px;
  padding: 12px 14px;
}
.pam-form-card h4 {
  font-size: 13px;
  color: #1f2a36;
  margin-bottom: 10px;
}
.pfc-radios {
  display: flex;
  flex-direction: column;
  gap: 7px;
}
.pfc-radio {
  display: flex;
  align-items: flex-start;
  gap: 8px;
  padding: 8px 10px;
  border: 1px solid #d9e2ea;
  border-radius: 3px;
  cursor: pointer;
  background: #fafcfd;
}
.pfc-radio.active {
  border-color: var(--rvs-accent);
  background: #f1f6f9;
}
.pfc-radio input {
  margin-top: 3px;
}
.pfc-radio strong {
  display: block;
  font-size: 12.2px;
  color: #1f2a36;
}
.pfc-radio span {
  display: block;
  font-size: 11.2px;
  color: #566473;
  margin-top: 2px;
}
.pfc-fields {
  margin-top: 10px;
  display: flex;
  flex-direction: column;
  gap: 8px;
  padding: 10px;
  background: #f5f8fa;
  border: 1px solid #d7e1e9;
  border-radius: 3px;
}
.pfc-fields.grid2 {
  display: grid;
  grid-template-columns: 1fr 1fr;
}
.pfc-fields label {
  display: flex;
  flex-direction: column;
  gap: 4px;
  font-size: 11.5px;
  font-weight: 600;
  color: #324252;
}
.pfc-fields input {
  padding: 5px 8px;
  border: 1px solid #bfd0de;
  border-radius: 2px;
  font-size: 12px;
  font-family: 'Consolas', 'Microsoft YaHei', sans-serif;
}
.pfc-submit-row {
  margin-top: 10px;
  display: flex;
  justify-content: flex-end;
}
.btn-save-tunnel {
  background: var(--rvs-accent);
  border: 1px solid var(--rvs-accent);
  color: #ffffff;
  padding: 6px 15px;
  border-radius: 2px;
  font-size: 12px;
  font-weight: 700;
  cursor: pointer;
}
.btn-save-tunnel:hover {
  background: var(--rvs-accent-hover);
}

.pam-more-guides summary {
  font-size: 12px;
  font-weight: 600;
  color: var(--rvs-accent);
  cursor: pointer;
  padding: 5px 2px;
}
.pam-tunnel-list {
  margin-top: 8px;
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.pam-guide-card {
  background: #ffffff;
  border: 1px solid #d2dce5;
  border-radius: 3px;
  padding: 10px 12px;
}
.pgc-head {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  gap: 10px;
  margin-bottom: 7px;
}
.pgc-head strong {
  font-size: 12.5px;
  color: #1f2a36;
}
.pgc-head p {
  font-size: 11.2px;
  color: #566473;
  margin-top: 2px;
}
.pgc-pre {
  background: #222b35;
  color: #dce4ec;
  padding: 8px 10px;
  border-radius: 2px;
  font-family: 'Consolas', monospace;
  font-size: 11px;
  line-height: 1.5;
  overflow-x: auto;
  white-space: pre-wrap;
}
</style>
