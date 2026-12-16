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
  retry_halted?: boolean
  last_error?: string
  error_at?: string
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

export interface BoardUpdatePayload extends BoardCreatePayload {
  clear_ssh_password?: boolean
  clear_jump_password?: boolean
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
  update: (id: number, data: BoardUpdatePayload) => api.put<BoardData>(`/boards/${id}`, data),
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
  start: (id: number, confirmText = '') =>
    api.post<ExperimentData>(`/experiments/${id}/start`, { confirm_text: confirmText }),
  stop: (id: number) => api.post<ExperimentData>(`/experiments/${id}/stop`),
  delete: (id: number) => api.delete(`/experiments/${id}`),
  run: (id: number, confirmText = '') =>
    api.post(`/experiments/${id}/run`, { confirm_text: confirmText }),
  runStep: (id: number, step: number, confirmText = '') =>
    api.post(`/experiments/${id}/step/${step}`, { confirm_text: confirmText }),
  getAiChatHistory: (boardId: number) =>
    api.get<{ messages: Array<{ role: 'user' | 'assistant'; content: string; model?: string }> }>(
      `/experiments/ai-chat/${boardId}`,
    ),
  aiChat: (boardId: number, message: string, llmConfigId?: number | null) =>
    api.post<{ reply: string; model_used?: string | null }>(`/experiments/ai-chat/${boardId}`, {
      message,
      llm_config_id: llmConfigId || null,
    }),
  clearAiChat: (boardId: number) => api.delete(`/experiments/ai-chat/${boardId}`),
}

// ===== LLM Provider Configs =====
export interface LLMPreset {
  key: string
  label: string
  provider_type: string
  base_url: string
  default_model: string
  placeholder_models: string
}

export interface LLMConfigItem {
  id: number
  name: string
  provider_type: string
  base_url: string
  has_api_key: boolean
  api_key_masked: string
  model_name: string
  is_default: boolean
  can_edit?: boolean
  updated_at: string
}

export const llmApi = {
  presets: () => api.get<{ presets: LLMPreset[] }>('/llm/presets'),
  listConfigs: () =>
    api.get<{
      configs: LLMConfigItem[]
      env_fallback: { display_name: string; provider_type: string; model_name: string } | null
    }>('/llm/configs'),
  createConfig: (data: {
    name: string
    provider_type: string
    base_url: string
    api_key: string
    model_name: string
    is_default?: boolean
  }) => api.post<LLMConfigItem>('/llm/configs', data),
  updateConfig: (
    id: number,
    data: {
      name: string
      provider_type: string
      base_url: string
      api_key: string
      model_name: string
      is_default?: boolean
    },
  ) => api.put<LLMConfigItem>(`/llm/configs/${id}`, data),
  activateConfig: (id: number) => api.post<LLMConfigItem>(`/llm/configs/${id}/activate`),
  deleteConfig: (id: number) => api.delete(`/llm/configs/${id}`),
  testConnection: (data: {
    config_id?: number | null
    provider_type?: string
    base_url?: string
    api_key?: string
    model_name?: string
  }) =>
    api.post<{
      success: boolean
      latency_ms?: number
      model?: string
      reply?: string
      error?: string
    }>('/llm/test', data),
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

// ===== Multicore Contention Studio =====
export interface CoreInterfererSpec {
  core_id: number
  enabled: boolean
  primitive: string
  working_set_kb: number
  stride_bytes: number
  access_mode: string
  custom_c_code: string
}

export interface VictimWorkloadSpec {
  kind: string
  working_set_kb: number
  iterations: number
  custom_c_code: string
  shell_command: string
}

export interface ContentionExperimentPayload {
  name: string
  board_id: number
  rounds: number
  victim: VictimWorkloadSpec
  interferers: CoreInterfererSpec[]
  override_full_c_source?: string
}

export interface ContentionRoundPoint {
  round: number
  solo_ms: number
  idle_bg_ms: number
  overhead_ms: number
  corun_ms: number
  net_delay_ms: number
  slowdown: number
  temp_c: number
}

export interface ContentionSummaryStats {
  total_rounds?: number
  trimmed_rounds?: number
  dropped_round_numbers?: number[]
  solo_mean_ms?: number
  overhead_mean_ms?: number
  corun_mean_ms?: number
  net_delay_mean_ms?: number
  net_delay_std_ms?: number
  slowdown_ratio?: number
  net_delay_pct?: number
  t_stat?: number
  p_value?: number
  significant_3pct?: boolean
  max_temp_c?: number | null
  thermal_safe?: boolean
}

export interface ContentionRunData {
  id: number
  user_id: number
  board_id: number
  name: string
  status: string
  config: Record<string, any>
  metrics: {
    rounds?: ContentionRoundPoint[]
    summary?: ContentionSummaryStats
    phase?: string
  }
  generated_code: string
  log: string
  error_reason: string
  created_at: string
  completed_at: string | null
  is_demo?: boolean
}

export interface ContentionPreset {
  key: string
  name: string
  desc: string
  interferers: CoreInterfererSpec[]
}

export interface CProgramLibraryItem {
  key: string
  id: number | null
  name: string
  category: string
  source_type: string
  working_set_kb: number
  default_iters: number
  recommended_train: boolean
  sensitivity_tags: string
  description: string
  board_path: string
  compile_flags?: string
  run_args: string
  c_code: string
  is_builtin: boolean
}

export interface AutoTuneCandidateItem {
  eval_index: number
  stage: string
  sig: string
  label: string
  active_cores: number
  dominant_primitive: string
  interferers: CoreInterfererSpec[]
  geo_slowdown: number
  best_so_far: number
  mean_net_pct: number
  max_temp_c?: number | null
  per_program: Array<{
    prog_key: string
    prog_name: string
    solo_ms: number
    corun_ms: number
    net_delay_ms: number
    slowdown: number
    net_pct: number
  }>
}

export interface AutoTuneJobData {
  id: number
  user_id: number
  board_id: number
  name: string
  mode: string
  status: string
  budget: number
  suite_size_k: number
  rounds_per_eval: number
  programs: Array<{
    key: string
    name: string
    category: string
    working_set_kb: number
    solo_ms?: number
    overhead_ms?: number
  }>
  result: {
    phase?: string
    evaluated?: number
    budget?: number
    llc_kb?: number
    bg_cores?: number
    programs?: Array<{ key: string; name: string; solo_ms?: number }>
    history?: AutoTuneCandidateItem[]
    top_suite?: AutoTuneCandidateItem[]
    coverage?: {
      basic_eq_covered?: number
      basic_eq_total?: number
      syntactic_pairs?: number
      observable_pairs?: number
      syntactic_total_pct?: number
      observable_total_pct?: number
      masking_rate_pct?: number
      primitive_entropy?: number
      peak_geo_slowdown?: number
    }
  }
  log: string
  error_reason: string
  created_at: string
  completed_at: string | null
  is_demo?: boolean
}

export const contentionApi = {
  catalog: (llcKb = 1024, totalCores = 4) =>
    api.get<{
      primitives: Array<{ key: string; label: string; color: string; target_hw: string; desc: string }>
      victim_templates: Array<{
        key: string
        label: string
        default_kb: number
        default_iters: number
        channels: string[]
      }>
      presets: ContentionPreset[]
    }>('/contention/catalog', { params: { llc_kb: llcKb, total_cores: totalCores } }),
  previewCode: (spec: ContentionExperimentPayload) =>
    api.post<{ c_source: string }>('/contention/preview-code', spec),
  listRuns: (boardId?: number) =>
    api.get<ContentionRunData[]>('/contention/runs', {
      params: boardId ? { board_id: boardId } : {},
    }),
  getRun: (id: number) => api.get<ContentionRunData>(`/contention/runs/${id}`),
  startRun: (spec: ContentionExperimentPayload) =>
    api.post<ContentionRunData>('/contention/runs', spec),
  stopRun: (id: number) => api.post<ContentionRunData>(`/contention/runs/${id}/stop`),
  deleteRun: (id: number) => api.delete(`/contention/runs/${id}`),
  // C Program Library & Auto-Tuning
  listCLibrary: () => api.get<{ programs: CProgramLibraryItem[] }>('/contention/c-library'),
  addCProgram: (data: {
    name: string
    category?: string
    source_type: string
    c_code?: string
    board_path?: string
    compile_flags?: string
    run_args?: string
    working_set_kb?: number
    default_iters?: number
    sensitivity_tags?: string
    description?: string
  }) => api.post<{ success: boolean; key: string; programs: CProgramLibraryItem[] }>('/contention/c-library', data),
  scanBoardDir: (boardId: number, directory: string) =>
    api.post<{ files: Array<{ name: string; path: string; source_type: string; label: string }> }>(
      '/contention/c-library/scan-board',
      { board_id: boardId, directory },
    ),
  deleteCProgram: (id: number) => api.delete(`/contention/c-library/${id}`),
  listAutoTuneJobs: (boardId?: number) =>
    api.get<AutoTuneJobData[]>('/contention/autotune', {
      params: boardId ? { board_id: boardId } : {},
    }),
  getAutoTuneJob: (id: number) => api.get<AutoTuneJobData>(`/contention/autotune/${id}`),
  startAutoTune: (data: {
    name: string
    board_id: number
    program_keys: string[]
    mode: string
    budget: number
    suite_size_k: number
    rounds_per_eval: number
  }) => api.post<AutoTuneJobData>('/contention/autotune', data),
  stopAutoTune: (id: number) => api.post<AutoTuneJobData>(`/contention/autotune/${id}/stop`),
  deleteAutoTune: (id: number) => api.delete(`/contention/autotune/${id}`),
}

// ===== Health =====
export const healthApi = {
  check: () => api.get('/health'),
}

export default api
