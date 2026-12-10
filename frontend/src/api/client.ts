import axios from 'axios'

const api = axios.create({
  baseURL: '/api',
  timeout: 60000,
})

// 自动带 token
api.interceptors.request.use((config) => {
  const token = localStorage.getItem('token')
  if (token) {
    config.headers.Authorization = `Bearer ${token}`
  }
  return config
})

// 401 时跳回登录
api.interceptors.response.use(
  (r) => r,
  (err) => {
    if (err.response?.status === 401) {
      localStorage.removeItem('token')
      localStorage.removeItem('user')
      if (window.location.pathname !== '/login') {
        window.location.href = '/login'
      }
    }
    return Promise.reject(err)
  },
)

/** 生成适配 Vite 代理及生产反代的 WebSocket 基础地址 */
export function buildWsUrl(path: string): string {
  const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:'
  return `${protocol}//${window.location.host}${path}`
}

// ===== Auth =====
export interface LoginData {
  username: string
  password: string
}

export interface AuthResult {
  access_token: string
  user_id: number
  username: string
  display_name: string
  role: string
}

export interface PeerUser {
  id: number
  username: string
  display_name: string
  role: string
}

export interface AuditLogData {
  id: number
  user_id: number
  username: string
  action: string
  board_id: number | null
  board_name: string
  details: string
  created_at: string
}

export const authApi = {
  login: (data: LoginData) => api.post<AuthResult>('/auth/login', data),
  register: (data: LoginData & { display_name?: string }) =>
    api.post<AuthResult>('/auth/register', data),
  me: () => api.get('/auth/me'),
  peers: () => api.get<PeerUser[]>('/auth/peers'),
  auditLogs: (params?: { board_id?: number; limit?: number }) =>
    api.get<AuditLogData[]>('/auth/audit-logs', { params }),
}

// ===== Boards & Auto-Discovery =====
export interface BoardHwInfo {
  hostname?: string
  model?: string
  arch?: string
  kernel?: string
  is_rt_kernel?: boolean
  cpu_cores?: number
  cpu_name?: string
  llc_kb?: number
  governor?: string
  freq_mhz?: number
  temp_c?: number
  mem_total_mb?: number
  mem_avail_mb?: number
  shm_total_mb?: number
  shm_avail_mb?: number
  load_avg?: string
  polling_paused_for_lock?: boolean
  sampled_at?: string
}

export interface LanDeviceCandidate {
  ip: string
  port: number
  mac: string
  interface: string
  vendor: string
  ssh_banner: string
  suggested_user: string
  has_local_key: boolean
  already_managed: boolean
}

export interface BoardCreatePayload {
  name: string
  board_type: string
  conn_type: string
  host?: string
  port?: number
  username?: string
  ssh_password?: string
  ssh_alias?: string
  discovery_source?: string
  auto_maintain?: boolean
  jump_host?: string
  jump_port?: number
  jump_username?: string
  jump_password?: string
  serial_port?: string
  serial_baud?: number
  tags?: string
  description?: string
}

export interface BoardData {
  id: number
  name: string
  board_type: string
  status: string
  conn_type: string
  host: string
  port: number
  username: string
  ssh_alias: string
  discovery_source: string
  auto_maintain: boolean
  hw_info: BoardHwInfo
  jump_host: string
  serial_port: string
  serial_baud: number
  board_token: string | null
  tags: string
  description: string
  locked_by: number | null
  locked_by_name: string | null
  locked_at: string | null
  is_active: boolean
  last_heartbeat: string | null
}

export const boardApi = {
  list: () => api.get<BoardData[]>('/boards/'),
  get: (id: number) => api.get<BoardData>(`/boards/${id}`),
  create: (data: BoardCreatePayload) => api.post<BoardData>('/boards/', data),
  check: (id: number) => api.post<BoardData>(`/boards/${id}/check`),
  syncSsh: (probe = true) =>
    api.post<{
      sync: { added: number; updated: number; total_config_hosts: number }
      boards: BoardData[]
    }>('/boards/sync-ssh', null, { params: { probe } }),
  scanLan: () => api.post<{ devices: LanDeviceCandidate[] }>('/boards/scan-lan'),
  adoptLan: (data: {
    ip: string
    port?: number
    username?: string
    ssh_password?: string
    name?: string
  }) => api.post<BoardData>('/boards/adopt-lan', data),
  toggleAutoMaintain: (id: number, autoMaintain: boolean) =>
    api.patch<BoardData>(`/boards/${id}/auto-maintain`, { auto_maintain: autoMaintain }),
  lock: (id: number) => api.post<BoardData>(`/boards/${id}/lock`),
  unlock: (id: number, force = false) =>
    api.post<BoardData>(`/boards/${id}/unlock`, { force }),
  exec: (id: number, command: string, password?: string) =>
    api.post<{ output: string }>(`/boards/${id}/exec`, { command, password: password || '' }),
  delete: (id: number, password: string) =>
    api.delete(`/boards/${id}`, { data: { password } }),
}

// ===== Experiments =====
export interface StepItem {
  step: number
  action: string
  params: Record<string, any>
  note?: string
  status?: string
  result?: string
}

export interface ExperimentTemplate {
  key: string
  name: string
  board_id: number
  description: string
  steps: StepItem[]
  risk_level: string
}

export interface ExperimentData {
  id: number
  user_id: number
  board_id: number
  name: string
  description: string
  steps: string
  status: string
  result_summary: string
  result_data: string
  log: string
  has_dangerous_steps: boolean
  dangerous_warnings: string[]
  is_ai_driven: boolean
  created_at: string
  started_at: string | null
  completed_at: string | null
}

export const experimentApi = {
  templates: (boardId = 1) =>
    api.get<{ templates: ExperimentTemplate[] }>('/experiments/templates', {
      params: { board_id: boardId },
    }),
  list: (allTeam = true) =>
    api.get<ExperimentData[]>('/experiments/', { params: { all_team: allTeam } }),
  get: (id: number) => api.get<ExperimentData>(`/experiments/${id}`),
  create: (data: {
    board_id: number
    name: string
    description?: string
    steps: StepItem[]
    is_ai_driven?: boolean
  }) => api.post<ExperimentData>('/experiments/', data),
  run: (id: number, confirmText = '') =>
    api.post(`/experiments/${id}/run`, { confirm_text: confirmText }),
  runStep: (id: number, step: number, confirmText = '') =>
    api.post(`/experiments/${id}/step/${step}`, { confirm_text: confirmText }),
  aiChat: (boardId: number, message: string) =>
    api.post<{ reply: string }>(`/experiments/ai-chat/${boardId}`, { message }),
  clearAiChat: (boardId: number) => api.delete(`/experiments/ai-chat/${boardId}`),
}

// ===== Bookings =====
export interface BookingData {
  id: number
  user_id: number
  board_id: number
  title: string
  start_time: string
  end_time: string
  status: string
  shared_with: number[]
  created_at: string
}

export interface ScheduleSlot {
  id: number
  board_id: number
  title: string
  start: string
  end: string
  status: string
  user_id: number
  user_name: string
  shared_with: number[]
}

export const bookingApi = {
  list: () => api.get<BookingData[]>('/bookings/'),
  create: (data: { board_id: number; title?: string; start_time: string; end_time: string }) =>
    api.post('/bookings/', data),
  cancel: (id: number) => api.post(`/bookings/${id}/cancel`),
  share: (id: number, userIds: number[]) =>
    api.post(`/bookings/${id}/share`, { user_ids: userIds }),
  schedule: (date: string, days = 7) =>
    api.get<{ slots: ScheduleSlot[] }>('/bookings/schedule', { params: { date, days } }),
}

// ===== Health =====
export const healthApi = {
  check: () => api.get('/health'),
}

export default api
