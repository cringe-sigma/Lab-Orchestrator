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

export interface AiSubTokenResponse {
  access_token: string
  token_type: string
  sub_role: string
  sub_role_label: string
  parent_user_id: number
  parent_username: string
  expires_hours: number
  allowed_permissions: string[]
  blocked_actions: string[]
}

export const authApi = {
  login: (data: LoginData) => api.post<AuthResult>('/auth/login', data),
  register: (data: LoginData & { display_name?: string }) =>
    api.post<AuthResult>('/auth/register', data),
  me: () => api.get('/auth/me'),
  peers: () => api.get<PeerUser[]>('/auth/peers'),
  auditLogs: (params?: { board_id?: number; limit?: number }) =>
    api.get<AuditLogData[]>('/auth/audit-logs', { params }),
  issueAiSubToken: (expiresHours = 24) =>
    api.post<AiSubTokenResponse>('/auth/ai-sub-token', { expires_hours: expiresHours }),
}

// ===== Boards & Auto-Discovery =====
export interface BoardMemoryCoreDetail {
  core_id: number
  uarch: string
  l1i_kb: number
  l1d_kb: number
  private_l2_kb: number
}

export interface BoardMemoryTopology {
  profile_id: string
  board_model: string
  soc_name: string
  isa_arch: string
  uarch: string
  has_mmu: boolean
  is_heterogeneous: boolean
  cpu_cores: number
  freq_mhz: number
  max_freq_mhz: number
  numa_nodes: number
  l1i_kb: number
  l1i_ways: number
  l1d_kb: number
  l1d_ways: number
  line_size_b: number
  has_private_l2: boolean
  private_l2_kb: number
  private_l2_ways: number
  llc_level: 'L2' | 'L3' | 'SRAM' | string
  llc_kb: number
  llc_ways: number
  llc_sets: number
  llc_shared_scope: string
  page_size_b: number
  hugepage_kb: number
  l1_tlb_spec: string
  l2_tlb_spec: string
  interconnect_name: string
  coherency_protocol: string
  dram_total_mb: number
  dram_type: string
  dram_geometry: string
  cores: BoardMemoryCoreDetail[]
  provenance?: Record<string, 'probed' | 'datasheet' | 'override' | 'default' | string>
  stats?: {
    probed_count: number
    datasheet_count: number
    override_count: number
    default_count: number
    total_fields: number
    completion_pct: number
    mode_label: string
  }
}

export interface BoardPowerConfig {
  driver: 'ssh_soft' | 'http_webhook' | 'usb_serial_relay' | 'aux_gpio' | 'custom_cmd' | string
  driver_label?: string
  has_hardware_switch?: boolean
  wiring_mode: 'power_rail' | 'physical_button' | string
  wol_mac?: string
  http_method?: string
  on_url?: string
  off_url?: string
  cycle_url?: string
  button_short_url?: string
  button_long_url?: string
  status_url?: string
  auth_token?: string
  has_auth_token?: boolean
  clear_auth_token?: boolean
  headers_json?: string
  on_body?: string
  off_body?: string
  relay_port?: string
  relay_baud?: number
  payload_format?: 'hex' | 'text' | string
  on_payload?: string
  off_payload?: string
  aux_board_id?: number | null
  gpio_pin?: number
  active_low?: boolean
  on_cmd?: string
  off_cmd?: string
  pulse_cmd?: string
  cycle_delay_sec?: number
  pulse_short_ms?: number
  pulse_long_ms?: number
  safe_shutdown_before_off?: boolean
  last_power_state?: string
  last_action?: string
  last_action_at?: string
}

export interface BoardPowerPresetItem {
  id: string
  name: string
  driver: string
  wiring_mode: string
  tip: string
  config: Partial<BoardPowerConfig>
}

export interface BoardHwInfo {
  hostname?: string
  model?: string
  soc_compatible?: string
  arch?: string
  kernel?: string
  is_rt_kernel?: boolean
  cpu_cores?: number
  cpu_name?: string
  llc_kb?: number
  page_size_b?: number
  hugepage_kb?: number
  numa_nodes?: number
  governor?: string
  freq_mhz?: number
  max_freq_mhz?: number
  temp_c?: number
  mem_total_mb?: number
  mem_avail_mb?: number
  shm_total_mb?: number
  shm_avail_mb?: number
  load_avg?: string
  gcc_ver?: string
  has_board_gcc?: boolean
  compiler_status?: {
    has_board_gcc: boolean
    board_gcc_ver: string
    has_host_cross: boolean
    host_cross_label: string
    effective_label: string
    ready: boolean
  }
  memory_topology?: BoardMemoryTopology
  memory_topology_overrides?: Record<string, any>
  power_control?: BoardPowerConfig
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
  channel?: string
  hostname?: string
  vendor: string
  ssh_banner: string
  suggested_user: string
  has_local_key: boolean
  already_managed: boolean
  inferred_topology?: BoardMemoryTopology
}

export interface LocalSerialCandidate {
  device: string
  description: string
  hwid: string
  vid_pid: string
  chip_vendor: string
  board_hint: string
  category: 'usb_board' | 'system_or_bt'
  suggested_baud: number
  suggested_name: string
  already_managed: boolean
  inferred_topology?: BoardMemoryTopology
}

export interface LocalBoardDiscoveryResult {
  sync: { added: number; updated: number; total_config_hosts: number }
  boards: BoardData[]
  ssh_devices: LanDeviceCandidate[]
  serial_ports: LocalSerialCandidate[]
  summary: {
    ssh_found: number
    ssh_unmanaged: number
    usb_serial_found: number
    usb_serial_unmanaged: number
    other_serial_found: number
    ssh_config_hosts: number
    scanned_interfaces: string[]
  }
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
  autoDetected: () =>
    api.get<{
      updated_at: string | null
      unmanaged_ssh: LanDeviceCandidate[]
      unmanaged_usb_serial: LocalSerialCandidate[]
    }>('/boards/auto-detected'),
  get: (id: number) => api.get<BoardData>(`/boards/${id}`),
  create: (data: BoardCreatePayload) => api.post<BoardData>('/boards/', data),
  update: (id: number, data: BoardUpdatePayload) => api.put<BoardData>(`/boards/${id}`, data),
  check: (id: number) => api.post<BoardData>(`/boards/${id}/check`),
  saveTopologyOverrides: (id: number, overrides: Record<string, any>, reset = false) =>
    api.patch<BoardData>(`/boards/${id}/topology-overrides`, { overrides, reset }),
  syncSsh: (probe = true) =>
    api.post<{
      sync: { added: number; updated: number; total_config_hosts: number }
      boards: BoardData[]
    }>('/boards/sync-ssh', null, { params: { probe } }),
  scanLan: () => api.post<{ devices: LanDeviceCandidate[] }>('/boards/scan-lan'),
  discoverLocal: (autoSyncSsh = true, deepSubnet = true) =>
    api.post<LocalBoardDiscoveryResult>('/boards/discover-local', null, {
      params: { auto_sync_ssh: autoSyncSsh, deep_subnet: deepSubnet },
    }),
  adoptLan: (data: {
    ip: string
    port?: number
    username?: string
    ssh_password?: string
    name?: string
  }) => api.post<BoardData>('/boards/adopt-lan', data),
  adoptSerial: (data: {
    serial_port: string
    serial_baud?: number
    board_type?: string
    name?: string
    description?: string
  }) => api.post<BoardData>('/boards/adopt-serial', data),
  toggleAutoMaintain: (id: number, autoMaintain: boolean) =>
    api.patch<BoardData>(`/boards/${id}/auto-maintain`, { auto_maintain: autoMaintain }),
  lock: (id: number) => api.post<BoardData>(`/boards/${id}/lock`),
  unlock: (id: number, force = false) =>
    api.post<BoardData>(`/boards/${id}/unlock`, { force }),
  exec: (id: number, command: string, password?: string) =>
    api.post<{ output: string }>(`/boards/${id}/exec`, { command, password: password || '' }),
  powerPresets: () =>
    api.get<{ drivers: Record<string, string>; presets: BoardPowerPresetItem[] }>('/boards/power-presets'),
  savePowerConfig: (id: number, config: Partial<BoardPowerConfig>) =>
    api.put<BoardData>(`/boards/${id}/power-config`, config),
  powerAction: (
    id: number,
    action: 'on' | 'off' | 'cycle' | 'button_short' | 'button_long' | 'soft_reboot' | 'soft_poweroff' | 'test',
    force = false,
  ) =>
    api.post<{
      ok: boolean
      action: string
      driver: string
      power_state?: string
      expect_boot?: boolean
      message: string
      board: BoardData
    }>(`/boards/${id}/power`, { action, force }),
  sshSetupStatus: () =>
    api.get<{
      has_local_key: boolean
      key_type: string
      pub_key_path: string
      pub_key_preview: string
      ssh_config_path: string
      user_presets: Array<{ key: string; label: string; username: string; hint: string }>
      removable_boot_volumes: Array<{
        drive: string
        volume_name: string
        size_mb: number
        ssh_enabled: boolean
        has_userconf: boolean
      }>
    }>('/boards/ssh-setup-status'),
  sshBootstrap: (data: {
    board_id?: number | null
    name?: string
    host: string
    port?: number
    username: string
    ssh_password?: string
    ssh_alias?: string
    install_pubkey?: boolean
    write_ssh_config?: boolean
    clear_password_after_key?: boolean
    auto_install_gcc?: boolean
    jump_host?: string
    jump_port?: number
    jump_username?: string
    jump_password?: string
  }) =>
    api.post<{
      ok: boolean
      passwordless_verified: boolean
      ssh_alias: string
      steps: Array<{ step: string; title: string; status: 'ok' | 'warn' | 'error'; detail: string }>
      env_check: {
        has_gcc: boolean
        gcc_version?: string
        has_perf: boolean
        perf_version?: string
        hostname: string
        arch: string
        shm_free_mb?: string
      }
      board: BoardData
    }>('/boards/ssh-bootstrap', data),
  serialEnableSsh: (data: {
    serial_port: string
    serial_baud?: number
    username?: string
    password?: string
  }) =>
    api.post<{
      ok: boolean
      detected_ips: string[]
      primary_ip: string
      message: string
      transcript: string
    }>('/boards/serial-enable-ssh', data),
  sdcardEnableSsh: (data: {
    drive: string
    create_userconf?: boolean
    username?: string
    password?: string
  }) =>
    api.post<{
      ok: boolean
      drive: string
      written_files: string[]
      message: string
    }>('/boards/sdcard-enable-ssh', data),
  installGcc: (id: number, sudo_password = '') =>
    api.post<{
      ok: boolean
      already_installed?: boolean
      needs_sudo_password?: boolean
      used_ssh_proxy?: boolean
      gcc_ver: string
      message: string
      log: string
      board: BoardData
    }>(`/boards/${id}/install-gcc`, { sudo_password }),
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
  source_mode?: 'synthetic' | 'real' | string
  primitive: string
  working_set_kb: number
  stride_bytes: number
  access_mode: string
  duty_pct?: number
  custom_c_code: string
  real_prog_key?: string
  real_prog_label?: string
  shell_command?: string
  tag_params?: Record<string, number | string>
}

export interface VictimWorkloadSpec {
  core_id?: number
  source_mode?: 'real' | 'synthetic' | string
  kind: string
  prog_key?: string
  prog_label?: string
  working_set_kb: number
  iterations: number
  stride_bytes?: number
  access_mode?: string
  duty_pct?: number
  custom_c_code: string
  shell_command: string
  compile_flags?: string
  tag_params?: Record<string, number | string>
}

export interface GccOptTargetStats {
  total_insns: number
  mem_loads: number
  mem_stores: number
  stack_spills: number
  simd_insns: number
  pair_bursts: number
  branches: number
  code_bytes: number
  mlp_level: string
}

export interface GccOptSidePayload {
  label?: string
  flags: string
  source_c?: string
  target_code: string
  line_to_c?: Record<string, number>
  stats: GccOptTargetStats
}

export interface GccOptInspectResponse {
  mode: 'offline_model' | 'board_gcc_live' | string
  output_format: 'objdump' | 'asm' | string
  same_source?: boolean
  c_unit: string
  opt_a: GccOptSidePayload
  opt_b: GccOptSidePayload
  behavior_shift_notes: string[]
}

export interface GccOptBenchmarkRow {
  label?: string
  flags: string
  code_bytes: number
  total_insns: number
  simd_insns: number
  stack_spills: number
  solo_ms: number
  corun_ms: number
  net_ms: number
  if_ratio: number
  checksum: string
  checksum_match: boolean
  solo_speedup_vs_first: number
  behavior_tag: string
}

export interface GccOptAbDelta {
  delta_solo_ms: number
  delta_corun_ms: number
  delta_interference_ms: number
  solo_cancellation_pct: number
  verdict: string
}

export interface GccOptBenchmarkResponse {
  mode: 'board_live_run' | 'offline_estimate' | string
  board_name?: string
  rounds?: number
  rows: GccOptBenchmarkRow[]
  ab_delta?: GccOptAbDelta | null
}

export type MultiBoardBgMode = 'real_apps' | 'worst_search'

export interface MultiBoardWorstSearchOption {
  option_id: string
  source_type: 'autotune_job' | 'arch_envelope' | string
  job_id: number | null
  job_name: string
  board_id: number | null
  board_name: string
  rank: number
  geo_slowdown: number
  short_tag: string
  title: string
  detail: string
  interferers: CoreInterfererSpec[]
  per_program_slowdown: Record<string, number>
}

export interface MultiBoardStageSpec {
  stage_id: string
  title: string
  role_code: string
  criticality: string
  rate_hz: number
  board_id?: number | null
  prog_key: string
  compile_flags: string
  working_set_kb: number
  iterations: number
  bg_mode?: MultiBoardBgMode
  bg_real_progs?: string[]
  bg_interferers?: CoreInterfererSpec[]
  bg_search_label?: string
  selected_worst_opt_id?: string
  bg_profile: string
  bg_intensity_pct: number
  stage_budget_ms: number
  ref_solo_ms: number
  ref_corun_ms: number
  ref_hwm_ms: number
}

export interface MultiBoardLinkSpec {
  from_stage: string
  to_stage: string
  protocol: string
  payload_kb: number
  ipc_ms: number
}

export interface MultiBoardScenarioTemplate {
  key: string
  name: string
  domain_tag: string
  topology_kind: 'pipeline' | 'fork_join' | string
  dataset_source: string
  dataset_url: string
  e2e_deadline_ms: number
  stages: MultiBoardStageSpec[]
  links: MultiBoardLinkSpec[]
}

export interface PublicDatasetMeta {
  id: string
  name: string
  org: string
  domain: string
  metrics: string
  url: string
}

export interface MultiBoardStageResult extends MultiBoardStageSpec {
  exec_source: 'live_board' | 'public_dataset_twin' | string
  board_name: string
  bg_mode?: MultiBoardBgMode
  bg_summary?: string
  bg_core_labels?: string[]
  solo_ms: number
  corun_ms: number
  hwm_ms: number
  net_delay_ms: number
  if_ratio: number
  jitter_ms: number
  budget_met: boolean
  ipc_in_ms: number
  start_solo_ms: number
  end_solo_ms: number
  start_corun_ms: number
  end_corun_ms: number
  start_hwm_ms: number
  end_hwm_ms: number
}

export interface MultiBoardRunResponse {
  scenario_key: string
  topology_kind: string
  exec_mode_label: string
  e2e_deadline_ms: number
  e2e_solo_ms: number
  e2e_corun_ms: number
  e2e_hwm_ms: number
  e2e_net_inflation_ms: number
  e2e_if_ratio: number
  e2e_slack_ms: number
  deadline_met: boolean
  bottleneck_stage_id: string
  stages: MultiBoardStageResult[]
  links: MultiBoardLinkSpec[]
}

export interface ContentionExperimentPayload {
  name: string
  board_id: number
  rounds: number
  framework_profile?: string
  collect_pmu?: boolean
  victim: VictimWorkloadSpec
  interferers: CoreInterfererSpec[]
  override_full_c_source?: string
}

export interface SlowAndSteadyStats {
  sample_n: number
  solo_p50_ms: number
  solo_p95_ms: number
  corun_p50_ms: number
  corun_p90_ms: number
  corun_p95_ms: number
  corun_p99_ms: number
  corun_max_ms: number
  corun_iqr_ms: number
  cv_pct: number
  slowdown_p50: number
  slowdown_p90: number
  slowdown_p95: number
  slowdown_p99: number
  slowdown_max: number
  median_ci95: [number, number]
  p95_ci95: [number, number]
  median_ci_var_pct: number
  p95_ci_var_pct: number
  is_steady_ci_5pct: boolean
  wilcoxon_p: number
  solo_ecdf: Array<{ ms: number; cdf: number }>
  corun_ecdf: Array<{ ms: number; cdf: number }>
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

export interface PmuResourceNode {
  id: string
  name: string
  role: 'O' | 'T'
  usage_pct: number
  visitors: string[]
  is_contended: boolean
  is_first_bottleneck: boolean
  severity: 'acceptable' | 'tolerable' | 'moderate' | 'unacceptable' | 'critical' | string
  severity_label: string
  metric_summary: string
}

export interface PmuResourceTopology {
  pmu_mode: string
  pmu_mode_label: string
  source_run_id?: number
  source_run_name?: string
  initiators: Array<{
    id: string
    label: string
    sub: string
    kind: 'SI' | 'NSI'
    active: boolean
    workload: string
    target_summary: string
  }>
  resources: Record<string, PmuResourceNode>
  transactions: Array<{
    initiator: string
    kind: 'SI' | 'NSI'
    nodes: string[]
    expr: string
  }>
  contended_components: string[]
  first_bottleneck: string
  channel_classification: string
  pmu_table: Array<{
    event: string
    target_component: string
    solo: number
    corun: number
    delta_pct: number
    usage_pct: number
  }>
  raw_pmu_rows?: Array<{
    event_key: string
    label: string
    solo_count: number
    corun_count: number
    delta_count: number
    delta_pct: number
  }>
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
  slow_and_steady?: SlowAndSteadyStats
  pmu_events?: Record<string, number>
  pmu_solo_events?: Record<string, number>
  pmu_topology?: PmuResourceTopology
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

export interface CProgramParamTagMeta {
  name: string
  kind: 'int' | 'float' | 'enum'
  default: number | string
  min?: number | null
  max?: number | null
  step?: number
  options?: Array<number | string>
  unit: string
  label: string
  desc: string
  recommended: number | string
  line: number
}

export interface CProgramCompatIssue {
  code: string
  severity: 'blocker' | 'caution' | 'info'
  short_tag: string
  category: string
  why: string
  fix: string
}

export interface CProgramBoardCompat {
  board_id: number | null
  board_name: string
  os_label: string
  run_status: 'verified' | 'unverified' | 'failed'
  run_count: number
  run_badge: string
  last_solo_ms: number | null
  last_peak_if: number | null
  verify_source_label: string
  verified_at: string | null
  risk_level: 'clean' | 'caution' | 'blocker'
  tier: 'recommended' | 'verified_ready' | 'check_notes' | 'unverified' | 'incompatible'
  tier_label: string
  fit_score: number
  llc_ratio: number
  llc_fit_tag: string
  goal_buckets: string[]
  issues: CProgramCompatIssue[]
}

export interface BoardCompatEnvSummary {
  board_id: number | null
  board_name: string
  board_type: string
  status: string
  arch: string
  kernel: string
  os_label: string
  llc_kb: number
  cores: number
  page_size_b: number
  aslr_mode: number
  thp_mode: string
  mem_avail_mb: number
  shm_avail_mb: number
  memlock_kb: string
  gcc_ver: string
  is_rt_kernel: boolean
}

export interface BoardCompatSummary {
  total: number
  verified_count: number
  recommended_count: number
  caution_count: number
  blocker_count: number
}

export interface CProgramLibraryItem {
  key: string
  id: number | null
  name: string
  author?: string
  prog_type?: string
  category: string
  source_type: string
  working_set_kb: number
  default_iters: number
  recommended_train: boolean
  shared_resources?: string[]
  extra_tags?: string[]
  sensitivity_tags: string
  description: string
  board_path: string
  compile_flags?: string
  run_args: string
  c_code: string
  param_tags?: CProgramParamTagMeta[]
  param_count?: number
  is_favorite?: boolean
  is_builtin: boolean
  compat?: CProgramBoardCompat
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
      primitives: Array<{
        key: string
        label: string
        color: string
        target_hw: string
        desc: string
        param_ranges?: Record<string, any>
      }>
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
  inspectAsm: (spec: ContentionExperimentPayload, compileOnBoard = false) =>
    api.post<{ mode: string; arch: string; c_source: string; asm_source: string }>(
      '/contention/inspect-asm',
      { spec, compile_on_board: compileOnBoard },
    ),
  inspectGccOpt: (data: {
    board_id?: number | null
    program_name?: string
    c_code?: string
    c_code_a?: string
    c_code_b?: string
    label_a?: string
    label_b?: string
    tag_params?: Record<string, number | string>
    tag_params_a?: Record<string, number | string>
    tag_params_b?: Record<string, number | string>
    working_set_kb?: number
    iterations?: number
    opt_a: string
    opt_b: string
    output_format?: 'objdump' | 'asm'
    compile_on_board?: boolean
  }) => api.post<GccOptInspectResponse>('/contention/inspect-gcc-opt', data),
  benchmarkGccOpts: (data: {
    board_id?: number | null
    program_name?: string
    c_code?: string
    tag_params?: Record<string, number | string>
    working_set_kb?: number
    iterations?: number
    opt_levels?: string[]
    variants?: Array<{
      label: string
      flags: string
      c_code: string
      tag_params?: Record<string, number | string>
    }>
    rounds?: number
    run_on_board?: boolean
  }) => api.post<GccOptBenchmarkResponse>('/contention/benchmark-gcc-opts', data),
  getMultiBoardCatalog: () =>
    api.get<{
      scenarios: MultiBoardScenarioTemplate[]
      public_datasets: PublicDatasetMeta[]
      worst_search_options?: MultiBoardWorstSearchOption[]
    }>('/contention/multiboard/catalog'),
  runMultiBoardScenario: (data: {
    scenario_key: string
    scenario_name?: string
    topology_kind: string
    e2e_deadline_ms: number
    rounds?: number
    stages: MultiBoardStageSpec[]
    links: MultiBoardLinkSpec[]
  }) => api.post<MultiBoardRunResponse>('/contention/multiboard/run', data),
  execCli: (command: string, boardId?: number | null) =>
    api.post<{
      command: string
      exit_code: number
      output_lang: 'text' | 'c' | 'asm' | 'sh'
      output: string
      meta?: Record<string, any>
    }>('/contention/cli-exec', {
      command,
      ...(boardId ? { board_id: boardId } : {}),
    }),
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
  listCLibrary: (boardId?: number | null) =>
    api.get<{
      programs: CProgramLibraryItem[]
      board_env?: BoardCompatEnvSummary
      compat_summary?: BoardCompatSummary
    }>('/contention/c-library', {
      params: boardId ? { board_id: boardId } : {},
    }),
  preflightBoardPrograms: (boardId: number, progKeys?: string[]) =>
    api.post<{
      preflight: {
        board_id: number
        board_name: string
        probed_count: number
        verified_count: number
        failed_count: number
        env: BoardCompatEnvSummary
      }
      programs: CProgramLibraryItem[]
      board_env: BoardCompatEnvSummary
      compat_summary: BoardCompatSummary
    }>('/contention/c-library/preflight-board', {
      board_id: boardId,
      prog_keys: progKeys || [],
    }),
  toggleCProgramFavorite: (progKey: string, favorite?: boolean) =>
    api.post<{ prog_key: string; is_favorite: boolean; favorite_keys: string[] }>(
      '/contention/c-library/favorite',
      { prog_key: progKey, ...(favorite !== undefined ? { favorite } : {}) },
    ),
  addCProgram: (data: {
    name: string
    author?: string
    prog_type?: string
    category?: string
    source_type: string
    c_code?: string
    board_path?: string
    compile_flags?: string
    run_args?: string
    working_set_kb?: number
    default_iters?: number
    shared_resources?: string[] | string
    extra_tags?: string[] | string
    sensitivity_tags?: string
    description?: string
  }) => api.post<{ success: boolean; key: string; programs: CProgramLibraryItem[] }>('/contention/c-library', data),
  scanBoardDir: (boardId: number, directory: string) =>
    api.post<{ files: Array<{ name: string; path: string; source_type: string; label: string }> }>(
      '/contention/c-library/scan-board',
      { board_id: boardId, directory },
    ),
  deleteCProgram: (id: number) => api.delete(`/contention/c-library/${id}`),
  updateCProgram: (
    id: number,
    data: {
      name: string
      author?: string
      prog_type?: string
      category?: string
      source_type: string
      c_code?: string
      board_path?: string
      compile_flags?: string
      run_args?: string
      working_set_kb?: number
      default_iters?: number
      shared_resources?: string[] | string
      extra_tags?: string[] | string
      sensitivity_tags?: string
      description?: string
    },
  ) => api.put<{ success: boolean; key: string; programs: CProgramLibraryItem[] }>(`/contention/c-library/${id}`, data),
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
    program_tag_overrides?: Record<string, Record<string, number | string>>
  }) => api.post<AutoTuneJobData>('/contention/autotune', data),
  stopAutoTune: (id: number) => api.post<AutoTuneJobData>(`/contention/autotune/${id}/stop`),
  deleteAutoTune: (id: number) => api.delete(`/contention/autotune/${id}`),
  generateBatchSweep: (data: {
    sweep_type:
      | 'preset_pack'
      | 'core_scaling'
      | 'ws_llc_sweep'
      | 'duty_sweep'
      | 'stride_sweep'
      | 'mode_sweep'
      | 'orthogonal_channels'
    llc_kb: number
    total_cores: number
    base_primitive?: string
    active_cores?: number
  }) => api.post<{ configs: BatchQueuedConfig[] }>('/contention/batch/generate-sweep', data),
  listBatchJobs: (boardId?: number) =>
    api.get<BatchJobData[]>('/contention/batch/jobs', {
      params: boardId ? { board_id: boardId } : {},
    }),
  getBatchJob: (id: number) => api.get<BatchJobData>(`/contention/batch/jobs/${id}`),
  startBatchJob: (data: {
    name: string
    board_id: number
    program_keys: string[]
    adhoc_targets?: Array<{ name: string; command: string; working_set_kb: number }>
    configs: Array<{
      id?: string
      label: string
      source_tag?: string
      interferers: CoreInterfererSpec[]
    }>
    rounds_per_pair: number
    cooldown_ms: number
    stop_on_error?: boolean
    program_tag_overrides?: Record<string, Record<string, number | string>>
  }) => api.post<BatchJobData>('/contention/batch/jobs', data),
  stopBatchJob: (id: number) => api.post<BatchJobData>(`/contention/batch/jobs/${id}/stop`),
  deleteBatchJob: (id: number) => api.delete(`/contention/batch/jobs/${id}`),
  getDataLedger: (boardId?: number, includeReference = false) =>
    api.get<DataLedgerPayload>('/contention/data-ledger', {
      params: {
        ...(boardId ? { board_id: boardId } : {}),
        include_reference: includeReference,
      },
    }),
  curateLedgerRows: (data: {
    row_uids: string[]
    starred?: boolean
    archived?: boolean
    dataset_group?: string
    note?: string
  }) => api.post<{ updated: number }>('/contention/data-ledger/curate', data),
  getPaperAnalysis: (
    boardId?: number,
    source: 'auto' | 'live' | 'reference' = 'live',
    runId?: number,
  ) =>
    api.get<PaperAnalysisPayload>('/contention/paper-analysis', {
      params: {
        ...(boardId ? { board_id: boardId } : {}),
        ...(runId ? { run_id: runId } : {}),
        source,
      },
    }),
  // 自定义争用方案保存、定向分享与全平台发布
  listSchemes: (scope: 'all' | 'mine' | 'shared_to_me' | 'platform' = 'all') =>
    api.get<{
      counts: { all: number; mine: number; shared_to_me: number; platform: number }
      schemes: ContentionSchemeItem[]
    }>('/contention/schemes', { params: { scope } }),
  createScheme: (data: ContentionSchemeUpsertPayload) =>
    api.post<ContentionSchemeItem>('/contention/schemes', data),
  updateScheme: (id: number, data: ContentionSchemeUpsertPayload) =>
    api.put<ContentionSchemeItem>(`/contention/schemes/${id}`, data),
  shareScheme: (
    id: number,
    data: { visibility: 'private' | 'shared' | 'platform'; shared_user_ids: number[] },
  ) => api.post<ContentionSchemeItem>(`/contention/schemes/${id}/share`, data),
  cloneScheme: (id: number, name = '') =>
    api.post<ContentionSchemeItem>(`/contention/schemes/${id}/clone`, { name }),
  markSchemeUsed: (id: number) =>
    api.post<{ success: boolean; use_count: number }>(`/contention/schemes/${id}/use`),
  deleteScheme: (id: number) => api.delete(`/contention/schemes/${id}`),
}

export interface DataLedgerPerCoreShare {
  core_id: number
  primitive: string
  channel_family: string
  channel_cn: string
  hw_unit: string
  working_set_kb: number
  ws_vs_llc_ratio: number
  stride_bytes: number
  access_mode: string
  duty_pct: number
  mechanism_note: string
  measured_1c_net_ms?: number | null
  is_estimated?: boolean
  estimation_basis?: string
  share_pct: number
  est_delay_ms: number
}

export interface DataLedgerPmuSummary {
  cycles_delta_pct: number | null
  cache_misses_delta_pct: number | null
  bus_cycles_delta_pct: number | null
  dtlb_misses_delta_pct: number | null
  cache_misses_corun: number
  bus_cycles_corun: number
  dtlb_misses_corun: number
}

export interface DataLedgerBoardCatalogItem {
  id: number
  name: string
  status: string
  model: string
  soc_name: string
  arch: string
  uarch: string
  cpu_cores: number
  llc_kb: number
  llc_level: string
  llc_ways: number
  line_size_b: number
  private_l2_kb: number
  l1d_kb: number
  l1i_kb: number
  interconnect_name: string
  coherency_protocol: string
  dram_type: string
  dram_geometry: string
  l2_tlb_spec: string
  governor: string
  freq_mhz: number
  max_freq_mhz: number
  kernel: string
  is_rt_kernel: boolean
  temp_c: number | null
  page_size_b: number
  aslr_mode: number
  thp_mode: string
  gcc_ver: string
  record_count: number
  topology_completion_pct: number
  topology_mode_label: string
}

export interface DataLedgerBatchCatalogItem {
  batch_key: string
  source_kind: 'SINGLE' | 'BATCH' | 'AUTOTUNE' | string
  source_id: number
  title: string
  board_id: number
  board_name: string
  record_count: number
  program_count: number
  geo_if: number
  max_hwm_if: number
  created_at: string
}

export interface DataLedgerRoundSample {
  r: number
  solo_ms: number
  corun_ms: number
  if_val: number
  temp_c?: number | null
}

export interface DataLedgerRow {
  uid: string
  batch_key?: string
  source_kind: 'SINGLE' | 'BATCH' | 'AUTOTUNE' | 'REF' | 'IMPORT'
  source_id: number
  source_title: string
  board_id: number
  board_name: string
  board_llc_kb?: number
  program_key: string
  program_name: string
  compile_flags?: string
  config_label: string
  dominant_channel: string
  channel_family?: 'LLC_CACHE' | 'CACHE_SPILL' | 'DRAM_ROW' | 'MMU_TLB' | 'MEM_BW' | 'BUS_COH' | 'HETERO_MULTI' | 'IDLE_BASE' | string
  active_cores: number
  total_ws_kb: number
  core_summary: string
  interferers: CoreInterfererSpec[]
  per_core_shares?: DataLedgerPerCoreShare[]
  rounds_n: number
  solo_ms: number
  solo_min_ms?: number
  solo_max_ms?: number
  overhead_ms: number
  min_ms: number
  q1_ms?: number
  mean_ms: number
  p50_ms: number
  q3_ms?: number
  p95_ms: number
  hwm_ms: number
  std_ms?: number
  iqr_ms?: number
  span_ms?: number
  ci95_low_ms?: number
  ci95_high_ms?: number
  tail_jitter_ms?: number
  net_delay_ms: number
  net_pct: number
  min_if?: number
  q1_if?: number
  p50_if?: number
  q3_if?: number
  if_trim: number
  ci95_low_if?: number
  ci95_high_if?: number
  p95_if: number
  hwm_if: number
  cv_pct: number
  has_raw_rounds?: boolean
  round_samples?: DataLedgerRoundSample[]
  p_value: number | null
  significant_3pct: boolean
  temp_c: number | null
  has_pmu?: boolean
  pmu_summary?: DataLedgerPmuSummary | null
  created_at: string
  starred: boolean
  archived: boolean
  dataset_group: string
  note: string
}

export interface DataLedgerPayload {
  live_count: number
  total_count: number
  boards_catalog?: DataLedgerBoardCatalogItem[]
  experiment_batches?: DataLedgerBatchCatalogItem[]
  facets: {
    programs: string[]
    channels: string[]
    dataset_groups: string[]
  }
  rows: DataLedgerRow[]
}

export interface BatchQueuedConfig {
  id: string
  label: string
  source_tag: string
  summary?: string
  interferers: CoreInterfererSpec[]
}

export type SchemeVisibility = 'private' | 'shared' | 'platform'
export type SchemeKind = 'single' | 'suite'

export interface ContentionSchemeUpsertPayload {
  name: string
  description?: string
  tags?: string
  scheme_type: SchemeKind
  ref_llc_kb?: number
  ref_cores?: number
  rounds?: number
  collect_pmu?: boolean
  payload: {
    victim?: VictimWorkloadSpec
    interferers?: CoreInterfererSpec[]
    override_full_c_source?: string
    configs?: Array<{
      id?: string
      label: string
      source_tag?: string
      interferers: CoreInterfererSpec[]
    }>
  }
  visibility: SchemeVisibility
  shared_user_ids: number[]
}

export interface ContentionSchemeItem {
  id: number
  owner_id: number
  owner_name: string
  owner_username: string
  is_owner: boolean
  can_manage: boolean
  name: string
  description: string
  tags: string[]
  scheme_type: SchemeKind
  ref_llc_kb: number
  ref_cores: number
  rounds: number
  collect_pmu: boolean
  visibility: SchemeVisibility
  shared_user_ids: number[]
  shared_users: Array<{ id: number; username: string; display_name: string; role: string }>
  use_count: number
  forked_from_id: number | null
  config_count: number
  active_cores: number
  channels: string[]
  summary_line: string
  detail_lines: string[]
  payload: {
    victim?: VictimWorkloadSpec
    interferers?: CoreInterfererSpec[]
    override_full_c_source?: string
    configs?: Array<{
      id?: string
      label: string
      source_tag?: string
      interferers: CoreInterfererSpec[]
    }>
  }
  created_at: string
  updated_at: string
}

export interface BatchMatrixCell {
  pair_seq: number
  prog_idx: number
  prog_key: string
  prog_name: string
  cfg_idx: number
  cfg_label: string
  cfg_tag: string
  active_cores: number
  solo_ms: number
  overhead_ms: number
  min_ms: number
  mean_ms: number
  p50_ms: number
  p95_ms: number
  hwm_ms: number
  net_delay_ms: number
  net_pct: number
  if_trim: number
  p95_if: number
  hwm_if: number
  cv_pct: number
  significant_3pct: boolean
  temp_c: number | null
}

export interface BatchJobData {
  id: number
  user_id: number
  board_id: number
  name: string
  status: 'running' | 'completed' | 'failed' | 'stopped'
  is_demo?: boolean
  rounds_per_pair: number
  cooldown_ms: number
  stop_on_error: boolean
  programs: Array<{
    idx: number
    key: string
    name: string
    category: string
    working_set_kb: number
    solo_ms: number | null
    solo_p95_ms: number | null
    overhead_ms: number | null
  }>
  configs: Array<{
    idx: number
    id: string
    label: string
    source_tag: string
    summary: string
    active_cores: number
    interferers: CoreInterfererSpec[]
  }>
  result: {
    phase?: string
    llc_kb?: number
    bg_cores?: number
    completed_pairs?: number
    total_pairs?: number
    completed_configs?: number
    total_configs?: number
    max_temp_c?: number | null
    peak_if?: number
    peak_hwm_if?: number
    peak_pair_label?: string
    programs?: Array<{
      idx: number
      key: string
      name: string
      category: string
      working_set_kb: number
      solo_ms: number | null
      solo_p95_ms?: number | null
      overhead_ms: number | null
    }>
    config_summaries?: Array<{
      cfg_idx: number
      label: string
      source_tag: string
      summary: string
      active_cores: number
      geo_if: number
      max_hwm_if: number
    }>
    matrix?: Array<Array<BatchMatrixCell | null>>
    flat_rows?: BatchMatrixCell[]
  }
  log: string
  error_reason: string
  created_at: string
  completed_at: string | null
}

export interface PaperFrameworkMeta {
  id: string
  short_name: string
  venue: string
  authors: string
  focus: string
  c_mechanisms: string[]
  analysis_metrics: string[]
  tune_mode: string
  accent_color: string
}

export interface PaperAnalysisPayload {
  source: 'live_board' | 'reference_pi4' | 'reference_dataset' | 'empty_live'
  live_record_count?: number
  board_title: string
  slow_and_steady_run_name?: string
  selected_run_id?: number | null
  available_runs?: Array<{
    run_id: number
    run_name: string
    rounds_count: number
    solo_mean_ms: number
    corun_mean_ms: number
    corun_max_ms: number
    slowdown_ratio: number
  }>
  frameworks: PaperFrameworkMeta[]
  tim_coupling: {
    single_channels: Array<{
      channel: string
      channel_label: string
      one_core_slowdown: number | null
      one_core_net_pct: number | null
      multi_core_slowdown: number
      multi_core_net_pct: number
      saturation_gain_ratio: number | null
    }>
    combined_synergy: Array<{
      label: string
      active_cores: number
      channels: string[]
      channel_names: string[]
      actual_slowdown: number
      p95_slowdown: number
      actual_net_pct: number
      expected_linear_pct: number
      max_single_homo_pct: number
      synergy_eta: number
      regime: string
      regime_label: string
    }>
    amc20193_evidence_rows: Array<{
      label: string
      active_cores: number
      channels: string[]
      channel_names: string[]
      is_combined: boolean
      slowdown: number
      p95_slowdown: number
      net_pct: number
      cv_pct: number
    }>
  }
  slow_and_steady: SlowAndSteadyStats
  pmu_topology?: PmuResourceTopology
  pmu_runs_history?: Array<{
    run_id: number
    run_name: string
    slowdown_ratio: number
    solo_mean_ms: number
    corun_mean_ms: number
    topology: PmuResourceTopology
  }>
  multicore_timing_profile?: MulticoreTimingProfile
  duty_response_curve: Array<{
    duty_pct: number
    cache_if: number
    mem_if: number
    hetero_if: number
  }>
  framework_comparison: Array<{
    key: string
    name: string
    venue: string
    observable_cov_pct: number
    masking_pct: number
    p95_peak_slowdown: number
    regression_detect_pct: number
    mitigation_detect_pct: number
    strength: string
  }>
  sweet_spot_buckets: Array<{
    range_label: string
    mser_detect_pct: number
    disparity_detect_pct: number
    zone: string
  }>
  exports: {
    markdown: string
    latex: string
  }
}

export interface MulticoreTimingProfile {
  etp_histogram: {
    target_name: string
    observed_rounds: number
    profile_samples: number
    overhead_mean_ms?: number
    axis_min_ms: number
    axis_max_ms: number
    bin_width_ms: number
    solo_min_ms: number
    solo_mean_ms: number
    solo_hwm_ms: number
    corun_min_ms: number
    corun_mean_ms: number
    corun_p50_ms: number
    corun_p95_ms: number
    corun_hwm_ms: number
    hwm_slowdown_if: number
    default_budget_mult: number
    default_budget_ms: number
    bins: Array<{
      bin_idx: number
      start_ms: number
      end_ms: number
      center_ms: number
      solo_count: number
      corun_count: number
      solo_pct: number
      corun_pct: number
    }>
  }
  scenario_boxplots: Array<{
    id: string
    label: string
    channel_tag: string
    active_cores: number
    min_ms: number
    q1_ms: number
    median_ms: number
    mean_ms: number
    q3_ms: number
    p95_ms: number
    hwm_ms: number
    iqr_ms: number
    p95_if: number
    hwm_if: number
    net_pct: number
    hem_rate_kev_ms: number
  }>
  core_swimlanes: {
    total_window_ms: number
    phase_boundaries: Array<{
      id: string
      title: string
      start_ms: number
      end_ms: number
    }>
    tracks: Array<{
      core_id: number
      core_name: string
      role: string
      utilization_pct: number
      segments: Array<{
        start_ms: number
        end_ms: number
        state: string
        primitive?: string
        label: string
      }>
    }>
    active_bg_cores?: number
    bus_load_trace: Array<{
      t_ms: number
      load_pct: number
    }>
    peak_bus_load_pct: number
  }
  hem_correlation: {
    points: Array<{
      label: string
      channel_tag: string
      active_cores: number
      hem_rate_kev_ms: number
      slowdown_if: number
      hwm_if: number
    }>
    regression: {
      slope: number
      intercept: number
      r_squared: number
      saturation_knee_kev_ms: number
    }
    authority_bars: Array<{
      channel_id: string
      channel_name: string
      victim_solo_rate: number
      stressor_injected_rate: number
      combined_corun_rate: number
      unit: string
      contribution_pct: number
      status: string
    }>
  }
}

// ===== System & Public Access Endpoints =====
export interface PublicTunnelStatus {
  enabled: boolean
  mode: 'cloudflare_quick' | 'cloudflare_token' | 'localhost_run' | 'ssh_reverse' | string
  state: 'running' | 'starting' | 'stopped' | 'error' | string
  public_url: string
  transport_protocol?: string
  direct_edges?: string[]
  bypassed_fake_ip?: boolean
  registered_connections?: number
  last_health_ok_at?: string | null
  last_health_latency_ms?: number | null
  started_at: string | null
  pid: number | null
  cloudflared_installed: boolean
  cloudflared_path: string
  last_error: string
  recent_logs: string[]
  config: {
    enabled: boolean
    mode: string
    custom_domain_url: string
    has_cf_token: boolean
    vps_host: string
    vps_user: string
    vps_ssh_port: number
    vps_remote_port: number
  }
}

export interface PublicTunnelConfigureInput {
  enabled?: boolean
  mode?: string
  cf_token?: string
  custom_domain_url?: string
  vps_host?: string
  vps_user?: string
  vps_ssh_port?: number
  vps_remote_port?: number
}

export interface PublicAccessInfo {
  hostname: string
  port: number
  dual_stack: boolean
  has_public_ipv6: boolean
  primary_qr_url: string
  tunnel?: PublicTunnelStatus | null
  endpoints: Array<{
    scope: string
    badge: string
    label: string
    url: string
    note: string
  }>
  tunnel_guides: Array<{
    id: string
    title: string
    summary: string
    commands: string[]
  }>
}

export const systemApi = {
  accessEndpoints: (port = 8088) =>
    api.get<PublicAccessInfo>('/access-endpoints', { params: { port } }),
  tunnelStatus: () => api.get<PublicTunnelStatus>('/public-tunnel'),
  configureTunnel: (data: PublicTunnelConfigureInput) =>
    api.post<PublicTunnelStatus>('/public-tunnel/configure', data),
  restartTunnel: () => api.post<PublicTunnelStatus>('/public-tunnel/restart'),
}

// ===== AI Read-Only Sub-User Analyst & Global Copilot =====
export interface UiKeyButtonGuide {
  label: string
  button_text: string
  route: string
  tip: string
}

export interface UiPageOperationGuide {
  key: string
  route: string
  page_title: string
  summary: string
  recommended_configs: string[]
  key_buttons: UiKeyButtonGuide[]
}

export interface AiAnalystCapabilities {
  role: string
  role_hierarchy: string
  security_guarantee: string
  caller_is_ai_subuser?: boolean
  readonly_endpoints: Array<{ method: string; path: string; desc: string }>
  function_calling_tools: Array<{ name: string; description: string; input_schema: Record<string, any> }>
}

export const aiAnalystApi = {
  capabilities: () => api.get<AiAnalystCapabilities>('/ai-analyst/capabilities'),
  uiGuide: (routeHint: string) =>
    api.get<{
      current_page: UiPageOperationGuide
      parameter_cheat_sheet: string[]
      all_modules_index: Array<{ key: string; page_title: string; route: string; summary: string }>
    }>('/ai-analyst/ui-guide', { params: { route_hint: routeHint } }),
  chat: (data: {
    message: string
    board_id?: number | null
    current_route?: string
    llm_config_id?: number | null
  }) =>
    api.post<{
      reply: string
      model_used: string
      permission_role: string
      readonly_enforced: boolean
      suggested_buttons?: UiKeyButtonGuide[]
    }>('/ai-analyst/chat', data),
  history: (boardId = 0) =>
    api.get<{ messages: Array<{ role: 'user' | 'assistant'; content: string; model?: string }> }>(
      '/ai-analyst/chat/history',
      { params: { board_id: boardId } },
    ),
  clearHistory: (boardId = 0) =>
    api.delete('/ai-analyst/chat/history', { params: { board_id: boardId } }),
}

// ===== Health =====
export const healthApi = {
  check: () => api.get('/health'),
}

export default api
