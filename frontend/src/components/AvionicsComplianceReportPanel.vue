<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import type { DataLedgerBoardCatalogItem, DataLedgerRow } from '../api/client'

const props = defineProps<{
  rows: DataLedgerRow[]
  boardsCatalog?: DataLedgerBoardCatalogItem[]
  selectedBoardFilter?: string
}>()

type DalLevel = 'DAL_A' | 'DAL_B' | 'DAL_C' | 'DAL_D'
type ArchStyle = 'IMA_ARINC653' | 'FEDERATED_MCP'
type VerifApproach = 'STRESS_ENVELOPE' | 'FIXED_CORUN'
type ReportSectionTab = 'objectives' | 'channels' | 'wcet_margins' | 'hsi_do254' | 'traceability'

const dalLevel = ref<DalLevel>('DAL_A')
const archStyle = ref<ArchStyle>('IMA_ARINC653')
const verifApproach = ref<VerifApproach>('STRESS_ENVELOPE')
const safetyGamma = ref<number>(1.25)
const partitionBudgetFactor = ref<number>(3.2)
const systemDocId = ref<string>('AVN-MCP-AC20193-2026-01')
const subsystemName = ref<string>('机载多核实时计算处理单元 (MCP-LRU)')
const activeSecTab = ref<ReportSectionTab>('objectives')
const copyMsg = ref('')

// 切换 DAL 等级时自动匹配工程推荐的 WCET 安全裕度系数 γ_safety（仍允许手动微调）
watch(dalLevel, (dl) => {
  if (dl === 'DAL_A') safetyGamma.value = 1.25
  else if (dl === 'DAL_B') safetyGamma.value = 1.18
  else if (dl === 'DAL_C') safetyGamma.value = 1.12
  else safetyGamma.value = 1.05
})

const DAL_META: Record<DalLevel, { label: string; severity: string; failureRate: string; objCodeReq: string }> = {
  DAL_A: {
    label: 'DAL A（灾难级 Catastrophic）',
    severity: '失效将导致飞机无法安全飞行与着陆',
    failureRate: '< 10⁻⁹ / 飞行小时',
    objCodeReq: '需满足 DO-178C §6.4.4.2 目标码与时序可追溯（含 MC/DC 与开启编译器优化时的目标码验证）及 AC 20-193 全部 10 项多核目标',
  },
  DAL_B: {
    label: 'DAL B（危险级 Hazardous）',
    severity: '失效导致安全裕度或机组工作负荷严重恶化',
    failureRate: '< 10⁻⁷ / 飞行小时',
    objCodeReq: '需满足 DO-178C §6.3.4.f 多核 WCET 上界确定、AC 20-193 干扰通道识别缓解与超时安全监控网',
  },
  DAL_C: {
    label: 'DAL C（重大级 Major）',
    severity: '失效显著降低系统安全裕度或功能能力',
    failureRate: '< 10⁻⁵ / 飞行小时',
    objCodeReq: '需满足 AC 20-193 共享资源干扰通道表征、最坏并发下任务时限符合性与超时保护',
  },
  DAL_D: {
    label: 'DAL D（轻微级 Minor · 多核共驻）',
    severity: '自身轻微级，但与高 DAL 软件共享同一多核处理器 (MCP)',
    failureRate: '< 10⁻³ / 飞行小时',
    objCodeReq: '依据 AC 20-193 §4.3：若未实施经验证的硬件鲁棒资源分区，共驻低 DAL 软件须受限于已验证的最大干扰带宽/流量配额',
  },
}

const REQUIRED_5_CHANNELS: Array<{
  key: string
  acId: string
  name: string
  do254Unit: string
  mitigationRule: string
}> = [
  {
    key: 'LLC_CACHE',
    acId: 'MCP-CH-01',
    name: '共享末级缓存容量驱逐与写回通道 (Shared LLC & WBQ)',
    do254Unit: 'Shared L2/L3 Unified Cache · MSHR 缺失状态寄存器 & 写回队列',
    mitigationRule: '实施页着色缓存分区 (Cache Page Coloring) 或硬件 Way Partitioning，隔离 DAL A/B 关键热工作集',
  },
  {
    key: 'DRAM_ROW',
    acId: 'MCP-CH-02',
    name: 'DRAM 存储体行缓冲冲突通道 (DRAM Bank Row-Buffer)',
    do254Unit: 'SDRAM Bank Sense-Amp 行激活/预充电阵列 (tRP + tRCD 惩罚)',
    mitigationRule: '通过 OS 物理页分配器实施按核 DRAM Bank Coloring，禁止跨分区共享同一物理 Bank',
  },
  {
    key: 'MMU_TLB',
    acId: 'MCP-CH-03',
    name: '共享二/三级 TLB 与硬件页表遍历通道 (MMU / PTW)',
    do254Unit: 'Shared Unified L2 TLB & Hardware Page-Table Walker',
    mitigationRule: '机载分区启动期采用静态 2MB HugePages + mlockall 全量预映射，运行期禁止缺页与动态页表驱逐',
  },
  {
    key: 'MEM_BW',
    acId: 'MCP-CH-04',
    name: '主存控制器带宽与仲裁队列通道 (Memory Controller Queue)',
    do254Unit: 'Memory Controller Read/Write Turnaround & AXI/ACE 仲裁队列',
    mitigationRule: '部署基于 PMU 缓存缺失中断的内存带宽监管器 (MemGuard / QoS Throttling)，强制每时间窗最大访存配额',
  },
  {
    key: 'BUS_COH',
    acId: 'MCP-CH-05',
    name: '片上缓存一致性嗅探互连与原子总线通道 (Coherency Interconnect)',
    do254Unit: 'ARM DSU / CoreLink CCI 嗅探过滤器与独占访存监视器',
    mitigationRule: '分区间通信仅允许通过 ARINC 653 采样/队列端口按 64B 缓存行对齐单向传递，禁用跨分区共享自旋锁',
  },
]

function resolveFamily(r: DataLedgerRow): string {
  const llc = Math.max(128, r.board_llc_kb || 1024)
  if (r.channel_family && r.channel_family !== 'IDLE_BASE') {
    if (r.channel_family === 'LLC_CACHE' && r.total_ws_kb > llc) return 'CACHE_SPILL'
    return r.channel_family
  }
  const p = (r.dominant_channel || '').toLowerCase()
  if (p === 'hetero') return 'HETERO_MULTI'
  if (p === 'row_buffer') return 'DRAM_ROW'
  if (p === 'tlb') return 'MMU_TLB'
  if (p === 'bus_coherency') return 'BUS_COH'
  if (p === 'cache' || p === 'asm_micro') return r.total_ws_kb > llc ? 'CACHE_SPILL' : 'LLC_CACHE'
  if (p === 'idle') return 'IDLE_BASE'
  return 'MEM_BW'
}

const evidenceRows = computed(() => props.rows.filter((r) => !r.archived))
const liveOnlyCount = computed(() => evidenceRows.value.filter((r) => r.source_kind !== 'REF').length)

// 当前取证涉及的目标开发板硬件/HSI 信息
const targetBoardsHsi = computed<DataLedgerBoardCatalogItem[]>(() => {
  const cat = props.boardsCatalog || []
  const usedIds = new Set(evidenceRows.value.map((r) => r.board_id))
  const matched = cat.filter((b) => usedIds.has(b.id))
  if (matched.length > 0) return matched
  return cat.slice(0, 1)
})

const primaryBoardHsi = computed<DataLedgerBoardCatalogItem | null>(() => targetBoardsHsi.value[0] || null)

// ==================== 表 1：AC 20-193 关联施压测试结果与硬件通道取证状态汇总 ====================
const channelEvidenceTable = computed(() => {
  const rows = evidenceRows.value
  const list = REQUIRED_5_CHANNELS.map((ch) => {
    // 严格区分：施压测试名称仅提供关联耗时观测，需检查 has_pmu 判断是否有 Linux perf 硬件计数器直接佐证
    const direct = rows.filter((r) => {
      const fam = resolveFamily(r)
      if (ch.key === 'LLC_CACHE') return fam === 'LLC_CACHE'
      if (ch.key === 'MEM_BW') return fam === 'MEM_BW' || fam === 'CACHE_SPILL'
      return fam === ch.key
    })
    const spillRelated =
      ch.key === 'LLC_CACHE' ? rows.filter((r) => resolveFamily(r) === 'CACHE_SPILL') : []
    const viaHetero = rows.filter(
      (r) =>
        resolveFamily(r) === 'HETERO_MULTI' &&
        (r.per_core_shares || []).some(
          (cs) =>
            cs.channel_family === ch.key ||
            (ch.key === 'MEM_BW' && cs.channel_family === 'CACHE_SPILL'),
        ),
    )
    const combined = [...direct, ...spillRelated, ...viaHetero]
    const pmuCount = combined.filter((r) => r.has_pmu).length
    if (!combined.length) {
      return {
        ...ch,
        covered: false,
        pmuVerified: false,
        pmuCount: 0,
        directCount: 0,
        totalCount: 0,
        meanIf: 1.0,
        p95If: 1.0,
        maxHwmIf: 1.0,
        maxNetMs: 0,
        hwProofLabel: '✗ 尚未执行关联施压测试',
        severityClass: 'UNTESTED' as 'LOW' | 'MODERATE' | 'SEVERE' | 'UNTESTED',
        severityLabel: '⚠ 尚未覆盖实测',
      }
    }
    const basePool = direct.length > 0 ? direct : combined
    const meanIf = basePool.reduce((a, b) => a + b.if_trim, 0) / basePool.length
    const p95If = Math.max(...basePool.map((x) => x.p95_if))
    let worstRow = combined[0]
    for (const x of combined) {
      if (x.hwm_if > worstRow.hwm_if) worstRow = x
    }
    const maxHwmIf = worstRow.hwm_if
    const maxNetMs = worstRow.net_delay_ms
    const sev: 'LOW' | 'MODERATE' | 'SEVERE' =
      maxHwmIf >= 2.0 ? 'SEVERE' : maxHwmIf >= 1.35 ? 'MODERATE' : 'LOW'
    const sevLbl =
      sev === 'SEVERE'
        ? '关联施压致慢显著 (建议隔离或核实 PMU)'
        : sev === 'MODERATE'
          ? '中度耗时增长 (需配额或裕度覆盖)'
          : '低度耗时影响 (裕度内可控)'
    const hwProofLabel =
      pmuCount > 0
        ? `✓ 含 ${pmuCount} 条 perf 硬件计数佐证`
        : '⚠ 仅施压测试名耗时观测 (无 perf 硬件通道证据)'
    return {
      ...ch,
      covered: true,
      pmuVerified: pmuCount > 0,
      pmuCount,
      directCount: direct.length,
      totalCount: combined.length,
      meanIf: Number(meanIf.toFixed(3)),
      p95If: Number(p95If.toFixed(3)),
      maxHwmIf: Number(maxHwmIf.toFixed(3)),
      maxNetMs: Number(maxNetMs.toFixed(3)),
      hwProofLabel,
      severityClass: sev,
      severityLabel: sevLbl,
    }
  })

  // 追加异构多通道耦合项 (AC 20-193 §6.5 Multi-Channel Coupling)
  const het = rows.filter((r) => resolveFamily(r) === 'HETERO_MULTI')
  const heteroSummary = {
    count: het.length,
    maxHwmIf: het.length ? Number(Math.max(...het.map((x) => x.hwm_if)).toFixed(3)) : 1.0,
    maxNetMs: het.length ? Number(Math.max(...het.map((x) => x.net_delay_ms)).toFixed(3)) : 0,
  }
  return { channels: list, heteroSummary }
})

// ==================== 表 2：DO-178C §6.3.4f 软件功能多核 WCET 与分区时间窗裕度核算 ====================
const softwareWcetTable = computed(() => {
  const byProg = new Map<string, DataLedgerRow[]>()
  for (const r of evidenceRows.value) {
    if (!byProg.has(r.program_name)) byProg.set(r.program_name, [])
    byProg.get(r.program_name)!.push(r)
  }
  const gamma = Math.max(1.0, Number(safetyGamma.value) || 1.2)
  const bFactor = Math.max(1.1, Number(partitionBudgetFactor.value) || 3.2)

  return Array.from(byProg.entries()).map(([progName, list]) => {
    const soloMed = [...list.map((x) => x.solo_ms)].sort((a, b) => a - b)[Math.floor(list.length / 2)] || 1
    let worstRow = list[0]
    for (const x of list) {
      if (x.hwm_ms > worstRow.hwm_ms) worstRow = x
    }
    const wcetObs = worstRow.hwm_ms
    const ifMax = Number((wcetObs / Math.max(0.01, worstRow.solo_ms)).toFixed(3))
    const wcetCert = Number((wcetObs * gamma).toFixed(3))
    const allocBudget = Number((soloMed * bFactor).toFixed(3))
    const slackMs = Number((allocBudget - wcetCert).toFixed(3))
    const slackPct = Number(((slackMs / Math.max(0.01, allocBudget)) * 100).toFixed(1))
    const maxRounds = Math.max(...list.map((x) => x.rounds_n || 0))
    const maxCv = Math.max(...list.map((x) => x.cv_pct || 0))
    const optFlags = Array.from(new Set(list.map((x) => x.compile_flags || '-O2'))).join('/')

    const compliant = slackMs >= 0
    return {
      programName: progName,
      sampleRecords: list.length,
      maxRounds,
      optFlags,
      soloMs: Number(soloMed.toFixed(3)),
      wcetObsMs: Number(wcetObs.toFixed(3)),
      ifMax,
      wcetCertMs: wcetCert,
      allocBudgetMs: allocBudget,
      slackMs,
      slackPct,
      maxCv: Number(maxCv.toFixed(2)),
      worstScenario: `${worstRow.config_label} (${worstRow.uid})`,
      compliant,
    }
  })
})

// ==================== 表 3：AC 20-193 / DO-178C / DO-254 十大符合性目标自动核查矩阵 ====================
const complianceObjectives = computed(() => {
  const b = primaryBoardHsi.value
  const chs = channelEvidenceTable.value.channels
  const coveredChCnt = chs.filter((c) => c.covered).length
  const pmuCoveredChCnt = chs.filter((c) => c.pmuVerified).length
  const hetCnt = channelEvidenceTable.value.heteroSummary.count
  const wcetRows = softwareWcetTable.value
  const failedBudgetCnt = wcetRows.filter((w) => !w.compliant).length
  const totalRecs = evidenceRows.value.length
  const hasRefMixed = evidenceRows.value.some((r) => r.source_kind === 'REF')
  const minRounds = evidenceRows.value.length ? Math.min(...evidenceRows.value.map((r) => r.rounds_n || 1)) : 0
  const hasHighOpt = wcetRows.some((w) => w.optFlags.includes('-O2') || w.optFlags.includes('-O3'))
  const severeChs = chs.filter((c) => c.severityClass === 'SEVERE')

  const isPerfGov = b ? b.governor === 'performance' : false
  const tempSafe = b && b.temp_c !== null ? b.temp_c < 70 : true

  type ObjStatus = 'PASS' | 'CONDITIONAL' | 'ACTION_REQ'
  const items: Array<{
    id: string
    stdRef: string
    title: string
    status: ObjStatus
    statusLabel: string
    evidenceSummary: string
    closingAction: string
  }> = [
    {
      id: 'OBJ-01',
      stdRef: 'AC 20-193 MCP_Planning_1',
      title: '多核处理器 (MCP) 硬件架构与活跃核心配置基线识别',
      status: b && totalRecs > 0 ? 'PASS' : 'ACTION_REQ',
      statusLabel: b && totalRecs > 0 ? '✓ 满足 (PASS)' : '✗ 待采集实测数据',
      evidenceSummary: b
        ? `已识别目标 MCP: ${b.model} (${b.soc_name}, ${b.uarch}, ${b.cpu_cores} 活跃物理核, ${archStyle.value === 'IMA_ARINC653' ? 'IMA 分区架构' : '联邦式控制器架构'}, 目标等级 ${DAL_META[dalLevel.value].label})。`
        : '尚未关联物理开发板硬件画像。',
      closingAction: b ? '将 SoC 勘误表 (Silicon Errata) 版本号归入《多核合格审定计划 (PSAC/PHAC)》。' : '请先在物理开发板上采集至少 1 组实验数据。',
    },
    {
      id: 'OBJ-02',
      stdRef: 'AC 20-193 MCP_Config_1 / DO-254 §6.2',
      title: '确定性时钟调频 (DVFS)、热节流裕度与内存锁存配置验证',
      status: !b ? 'ACTION_REQ' : isPerfGov && tempSafe ? 'PASS' : 'CONDITIONAL',
      statusLabel: !b ? '✗ 待核查' : isPerfGov && tempSafe ? '✓ 满足 (PASS)' : '⚠ 需锁定配置 (CONDITIONAL)',
      evidenceSummary: b
        ? `当前板卡调频器 governor=${b.governor || '未探测'} (${b.freq_mhz || '?'}MHz)，实测结温=${b.temp_c ?? '—'}°C，页大小=${b.page_size_b}B，THP=${b.thp_mode}，测试运行于 /dev/shm 内存文件系统。`
        : '无板卡遥测状态。',
      closingAction: isPerfGov
        ? '在机载 BSP 启动脚本固化 cpufreq=performance 与透明大页关闭策略。'
        : `【整改项】当前板卡处于 ${b?.governor || '动态'} 调频模式，适航取证前须锁定为 performance 定频模式以消除 DVFS 时钟漂移！`,
    },
    {
      id: 'OBJ-03',
      stdRef: 'AC 20-193 MCP_Resource_1 / DO-254 HSI',
      title: '片上共享硬件存储层次与硬件/软件接口 (HSI) 清单识别',
      status: b && b.topology_completion_pct >= 80 ? 'PASS' : 'CONDITIONAL',
      statusLabel: b && b.topology_completion_pct >= 80 ? '✓ 满足 (PASS)' : '⚠ 待补全规格',
      evidenceSummary: b
        ? `已完成 ${b.topology_completion_pct}% 存储拓扑取证 (${b.topology_mode_label})：L1D ${b.l1d_kb}KB / 私有L2 ${b.private_l2_kb}KB / 共享${b.llc_level} ${b.llc_kb}KB (${b.llc_ways}路, ${b.line_size_b}B行) / ${b.l2_tlb_spec} / ${b.interconnect_name} / ${b.dram_type} (${b.dram_geometry})。`
        : '待探测板端共享存储拓扑。',
      closingAction: '将上述共享部件清单作为 DO-254 硬件/软件接口文档 (HSI Appendix) 正式附件。',
    },
    {
      id: 'OBJ-04',
      stdRef: 'AC 20-193 MCP_Resource_2',
      title: '五大共享硬件通道关联施压测试与 PMU 硬件计数器取证核查',
      status:
        coveredChCnt === 5 && pmuCoveredChCnt === 5
          ? 'PASS'
          : coveredChCnt >= 3
            ? 'CONDITIONAL'
            : 'ACTION_REQ',
      statusLabel:
        coveredChCnt === 5 && pmuCoveredChCnt === 5
          ? '✓ 5/5 施压+PMU 完备'
          : coveredChCnt >= 3
            ? `⚠ 施压 ${coveredChCnt}/5 · PMU ${pmuCoveredChCnt}/5`
            : `✗ 仅施压 ${coveredChCnt}/5`,
      evidenceSummary: `关联施压测试已覆盖 ${coveredChCnt}/5 类，其中具备 Linux perf 硬件计数器直接佐证的通道为 ${pmuCoveredChCnt}/5 类；混合施压记录 ${hetCnt} 条。注意：施压测试名称（如主存带宽、共享缓存）仅代表测试负载配置，不等同于硬件物理通道实际占用率。`,
      closingAction:
        coveredChCnt === 5 && pmuCoveredChCnt === 5
          ? '施压测试与硬件事件计数器佐证均完备。'
          : '建议在「多核干扰实验台」勾选「☑ PMU」补充 perf 硬件事件采样，验证各施压测试对应的实际硬件缺失事件增量。',
    },
    {
      id: 'OBJ-05',
      stdRef: 'AC 20-193 MCP_Interference_1',
      title: '单通道与跨通道耦合协同干扰强度定量限界表征',
      status: totalRecs >= 4 && !hasRefMixed ? 'PASS' : totalRecs > 0 ? 'CONDITIONAL' : 'ACTION_REQ',
      statusLabel:
        totalRecs >= 4 && !hasRefMixed
          ? '✓ 实板定量表征完成'
          : hasRefMixed
            ? '⚠ 混有参考示例集'
            : '✗ 样本不足',
      evidenceSummary: `共纳入 ${totalRecs} 条记录（其中纯物理板实测 ${liveOnlyCount.value} 条），实测最高单轮减速比 HWM IF_max = ${
        totalRecs ? Math.max(...evidenceRows.value.map((x) => x.hwm_if)).toFixed(2) : '1.00'
      }×，异构组合峰值 ${channelEvidenceTable.value.heteroSummary.maxHwmIf.toFixed(2)}×。`,
      closingAction: hasRefMixed
        ? '【注意】当前筛选集勾选了内置参考示例数据，正式提交适航审查前请取消勾选仅保留 100% 实板数据。'
        : '保留单通道饱和与多通道异构搜索包络记录备查。',
    },
    {
      id: 'OBJ-06',
      stdRef: 'DO-178C §6.3.4.f (Table A-5) & MCP_WCET_1',
      title: `多核并发最坏执行时间 (WCET_cert = HWM × ${safetyGamma.value}×) 与分区时间窗符合性`,
      status: wcetRows.length === 0 ? 'ACTION_REQ' : failedBudgetCnt === 0 ? 'PASS' : 'ACTION_REQ',
      statusLabel:
        wcetRows.length === 0
          ? '✗ 无受测程序'
          : failedBudgetCnt === 0
            ? `✓ ${wcetRows.length}/${wcetRows.length} 款全部达标`
            : `✗ ${failedBudgetCnt}/${wcetRows.length} 款超出分区预算`,
      evidenceSummary:
        wcetRows.length > 0
          ? `按安全系数 γ=${safetyGamma.value}× 与分区预算基准 ${partitionBudgetFactor.value}×T_solo 核算 ${wcetRows.length} 款受测功能：${
              wcetRows.length - failedBudgetCnt
            } 款余量为正，${failedBudgetCnt} 款存在超时违约风险。`
          : '待导入受测软件功能记录。',
      closingAction:
        failedBudgetCnt === 0
          ? '当前分区时间窗裕度足以吸收最坏多核干扰包络。'
          : '需对超限功能所在的强干扰通道实施硬件隔离（如页着色/带宽节流）或扩大 ARINC 653 分区时间窗。',
    },
    {
      id: 'OBJ-07',
      stdRef: 'AC 20-193 MCP_Interference_2',
      title: '强干扰通道架构隔离与资源分区缓解措施明确性',
      status: severeChs.length === 0 ? 'PASS' : 'CONDITIONAL',
      statusLabel: severeChs.length === 0 ? '✓ 干扰温和可控' : `⚠ ${severeChs.length} 条高敏通道需强制隔离`,
      evidenceSummary:
        severeChs.length === 0
          ? '所有已测通道 HWM IF < 2.0×，无需额外硬件级改造即可由时间裕度吸收。'
          : `检测到 ${severeChs.length} 条高敏强干扰通道 (HWM IF ≥ 2.0×)：${severeChs.map((c) => `${c.acId}(${c.maxHwmIf}×)`).join('、')}。`,
      closingAction:
        severeChs.length === 0
          ? '保持静态核心亲和性绑定。'
          : '须在 RTOS/Hypervisor 层落实报告第 2 节所列 Cache/Bank 页着色、2MB 大页或 MemGuard 带宽限流并复测验证。',
    },
    {
      id: 'OBJ-08',
      stdRef: 'DO-178C §6.4.4.2 (DAL A/B 目标码一致性)',
      title: '编译器优化等级 (-O2/-O3) 目标码结构与访存时序可追溯性',
      status: dalLevel.value === 'DAL_A' && hasHighOpt ? 'CONDITIONAL' : 'PASS',
      statusLabel:
        dalLevel.value === 'DAL_A' && hasHighOpt ? '⚠ DAL A 需目标码核查' : '✓ 满足当前 DAL 要求',
      evidenceSummary: `受测构建采用编译参数 ${Array.from(new Set(wcetRows.map((w) => w.optFlags))).join(', ') || '-O2'}。`,
      closingAction:
        dalLevel.value === 'DAL_A' && hasHighOpt
          ? '依据 DO-178C §6.4.4.2，DAL A 开启 -O2/-O3 向量化或循环展开时，需配合本平台「代码与控制流图 / GCC 目标码对比器」归档汇编 CFG 一致性证据。'
          : '固化生产构建编译参数与工具链版本基线。',
    },
    {
      id: 'OBJ-09',
      stdRef: 'AC 20-193 MCP_Error_1',
      title: '分区执行超时监控 (Deadline Overrun Watchdog) 与故障隔离安全网',
      status: 'CONDITIONAL',
      statusLabel: '⚠ 需系统集成级闭环验证',
      evidenceSummary: `本平台已测出各功能审定级时间上界 WCET_cert（最高 ${
        wcetRows.length ? Math.max(...wcetRows.map((w) => w.wcetCertMs)).toFixed(2) : '—'
      } ms），为机载健康监控器 (HM) 提供了定量超时阈值依据。`,
      closingAction: '在机载分区操作系统 (如 VxWorks 653 / PikeOS / PREEMPT_RT Watchdog) 中将分区超时门限设为 WCET_cert 并验证故障降级处理。',
    },
    {
      id: 'OBJ-10',
      stdRef: 'DO-178C §6.4 (Table A-7) / DO-254 §10',
      title: '验证样本统计稳态性与原始实验台账 UID 双向可追溯性',
      status: totalRecs > 0 && minRounds >= 4 ? 'PASS' : 'CONDITIONAL',
      statusLabel: totalRecs > 0 && minRounds >= 4 ? '✓ 双向追溯完备' : '⚠ 建议增加单组轮次',
      evidenceSummary: `全部指标 100% 关联唯一实验台账 UID（共 ${totalRecs} 条，单组最少轮次 R=${minRounds}），包含配对单核基线、同步开销扣除与高水位记录。`,
      closingAction: minRounds >= 4 ? '将第 5 节 UID 追溯清单随《软件验证结果 (SVR)》归档。' : '正式审定取证建议单组配对测量轮次 R ≥ 8 轮以收窄 95% 置信区间。',
    },
  ]
  return items
})

const overallAuditStats = computed(() => {
  const list = complianceObjectives.value
  return {
    pass: list.filter((x) => x.status === 'PASS').length,
    cond: list.filter((x) => x.status === 'CONDITIONAL').length,
    action: list.filter((x) => x.status === 'ACTION_REQ').length,
    total: list.length,
  }
})

// ==================== 多格式正式适航辅助报告导出（Markdown / LaTeX / CSV / 独立可打印 HTML/PDF） ====================
function buildMarkdownReport(): string {
  const nowStr = new Date().toISOString().slice(0, 19).replace('T', ' ')
  const b = primaryBoardHsi.value
  const dm = DAL_META[dalLevel.value]
  const lines: string[] = [
    `# 机载多核处理器 (MCP) 共享资源干扰与 WCET 适航符合性辅助评估报告`,
    ``,
    `- **文档编号**：\`${systemDocId.value}\``,
    `- **受评机载子系统**：${subsystemName.value}`,
    `- **适用适航标准**：FAA AC 20-193 / EASA AMC 20-193 (*Use of Multi-Core Processors*)、RTCA DO-178C (§6.3.4.f / Table A-5 & A-7)、RTCA DO-254 (§6.2 HSI / §11.2 COTS MCP)`,
    `- **研制保证等级**：**${dm.label}**（失效概率指标 ${dm.failureRate}）`,
    `- **架构与验证方法**：${archStyle.value === 'IMA_ARINC653' ? 'IMA 综合模块化航电分区架构 (ARINC 653)' : '联邦式多核航电控制器'} · ${verifApproach.value === 'STRESS_ENVELOPE' ? '最坏干扰应力包络限界法' : '固定预期共驻任务配置法'}`,
    `- **审定安全裕度系数**：$\\gamma_{\\text{safety}} = ${safetyGamma.value}\\times$ · 分区时间窗核算基准 = $${partitionBudgetFactor.value}\\times T_{\\text{solo}}$`,
    `- **目标硬件平台**：${b ? `${b.model} (${b.soc_name}, ${b.uarch}, ${b.cpu_cores} 核, 共享${b.llc_level} ${b.llc_kb}KiB, 调频模式 ${b.governor || 'N/A'})` : '未指定'}`,
    `- **生成时间与样本量**：${nowStr} · 纳入实验台账证据 ${evidenceRows.value.length} 条（纯实板实测 ${liveOnlyCount.value} 条）`,
    ``,
    `---`,
    ``,
    `## 1. 适航符合性目标自动核查总表 (AC 20-193 / DO-178C / DO-254)`,
    ``,
    `| 目标编号 | 适航条款依据 | 符合性目标内容 | 自动核查结论 | 实测数据证据摘要 | 审定闭环建议 / 整改项 |`,
    `| :--- | :--- | :--- | :---: | :--- | :--- |`,
    ...complianceObjectives.value.map(
      (o) => `| **${o.id}** | ${o.stdRef} | ${o.title} | **${o.statusLabel}** | ${o.evidenceSummary} | ${o.closingAction} |`,
    ),
    ``,
    `## 2. 候选共享硬件通道、关联施压测试耗时与 PMU 硬件取证状态 (AC 20-193 MCP_Resource_2 & MCP_Interference_1/2)`,
    ``,
    `> **取证口径说明**：\`cache\`、\`memory\`、\`row_buffer\`、\`tlb\` 等标签仅代表**施压测试程序名称**，不直接代表物理硬件通道占用率；物理通道核实状态以实板 \`Linux perf\` 硬件性能计数器列为准。`,
    ``,
    `| 通道编号 | AC 20-193 候选硬件通道 | DO-254 共享硬件部件 | 关联测试数 (硬件取证状态) | 平均 IF | P95 IF | 最坏 HWM IF | 对应 +ΔT | 评估结论与架构隔离参考 |`,
    `| :--- | :--- | :--- | :--- | :---: | :---: | :---: | :---: | :--- |`,
    ...channelEvidenceTable.value.channels.map(
      (c) =>
        `| **${c.acId}** | ${c.name} | ${c.do254Unit} | ${c.totalCount} (${c.hwProofLabel}) | ${c.covered ? c.meanIf + '×' : '—'} | ${c.covered ? c.p95If + '×' : '—'} | **${c.covered ? c.maxHwmIf + '×' : '未测'}** | ${c.covered ? '+' + c.maxNetMs + ' ms' : '—'} | ${c.severityLabel}：${c.mitigationRule} |`,
    ),
    ``,
    `## 3. 机载软件功能多核 WCET 审定包络与分区时间窗裕度核算表 (DO-178C §6.3.4.f)`,
    ``,
    `| 受测软件功能 | 证据数(最大轮次) | 编译选项 | 单核基线 T_solo | 实测高水位 WCET_obs | 最坏减速比 IF_max | 审定上界 WCET_cert (×${safetyGamma.value}) | 分配分区时间窗 | 审定时限余量 Slack | 结论 |`,
    `| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |`,
    ...softwareWcetTable.value.map(
      (w) =>
        `| **${w.programName}** | ${w.sampleRecords} (R=${w.maxRounds}) | \`${w.optFlags}\` | ${w.soloMs} ms | ${w.wcetObsMs} ms | ${w.ifMax}× | **${w.wcetCertMs} ms** | ${w.allocBudgetMs} ms | ${w.slackMs >= 0 ? '+' : ''}${w.slackMs} ms (${w.slackPct}%) | ${w.compliant ? '✓ PASS' : '✗ EXCEEDED'} |`,
    ),
    ``,
    `## 4. 实验证据双向追溯清单 (DO-178C §6.4 Table A-7 Traceability Matrix, 前 40 条高水位排序)`,
    ``,
    `| 证据唯一 UID | 开发板 | 来源 | 受测功能 | 干扰工况描述 | 核数 | T_solo (ms) | HWM (ms) | HWM IF | 轮次 R |`,
    `| :--- | :--- | :---: | :--- | :--- | :---: | :---: | :---: | :---: | :---: |`,
    ...[...evidenceRows.value]
      .sort((a, b2) => b2.hwm_if - a.hwm_if)
      .slice(0, 40)
      .map(
        (r) =>
          `| \`${r.uid}\` | ${r.board_name} | ${r.source_kind} | ${r.program_name} | ${r.config_label} | ${r.active_cores}C | ${r.solo_ms} | ${r.hwm_ms} | **${r.hwm_if}×** | ${r.rounds_n} |`,
      ),
    ``,
  ]
  return lines.join('\n')
}

function buildLatexReport(): string {
  const esc = (s: string) => String(s || '').replace(/_/g, '\\_').replace(/%/g, '\\%').replace(/&/g, '\\&')
  return [
    `% Auto-generated Avionics Multicore Compliance Evidence Package (${systemDocId.value})`,
    `% Standards: FAA AC 20-193 / EASA AMC 20-193, RTCA DO-178C Sec 6.3.4f, RTCA DO-254 Sec 6.2 HSI`,
    `\\section*{Multicore Interference \\& WCET Compliance Summary (${esc(DAL_META[dalLevel.value].label)})}`,
    `\\begin{table*}[htbp]`,
    `\\centering`,
    `\\caption{DO-178C \\S6.3.4.f \\& AC 20-193 Multicore WCET Margin Verification ($\\gamma_{\\text{safety}} = ${safetyGamma.value}\\times$)}`,
    `\\begin{tabular}{lccccccc}`,
    `\\toprule`,
    `\\textbf{Airborne Function} & \\textbf{$T_{\\text{solo}}$ (ms)} & \\textbf{$\\text{WCET}_{\\text{obs}}$ (ms)} & \\textbf{$IF_{\\max}$} & \\textbf{$\\text{WCET}_{\\text{cert}}$ (ms)} & \\textbf{Budget (ms)} & \\textbf{Slack (ms)} & \\textbf{Status} \\\\`,
    `\\midrule`,
    ...softwareWcetTable.value.map(
      (w) =>
        `${esc(w.programName)} & ${w.soloMs} & ${w.wcetObsMs} & ${w.ifMax}$\\times$ & \\textbf{${w.wcetCertMs}} & ${w.allocBudgetMs} & ${w.slackMs >= 0 ? '+' : ''}${w.slackMs} & ${w.compliant ? 'PASS' : 'VIOLATED'} \\\\`,
    ),
    `\\bottomrule`,
    `\\end{tabular}`,
    `\\end{table*}`,
  ].join('\n')
}

function downloadFile(content: string, filename: string, mime = 'text/plain;charset=utf-8;') {
  const blob = new Blob([content], { type: mime })
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = filename
  a.click()
  URL.revokeObjectURL(url)
}

function exportMarkdown() {
  downloadFile(buildMarkdownReport(), `${systemDocId.value}_AC20-193_DO178C_DO254.md`)
}

function exportLatex() {
  downloadFile(buildLatexReport(), `${systemDocId.value}_WCET_Compliance.tex`)
}

function exportTraceCsv() {
  const esc = (v: unknown) => `"${String(v ?? '').replace(/"/g, '""')}"`
  const hd =
    'uid,board_name,source_kind,program_name,compile_flags,config_label,channel_family,active_cores,rounds_n,solo_ms,hwm_ms,hwm_if,wcet_cert_ms,created_at\n'
  const gamma = Number(safetyGamma.value) || 1.25
  const body = [...evidenceRows.value]
    .sort((a, b) => b.hwm_if - a.hwm_if)
    .map((r) =>
      [
        esc(r.uid),
        esc(r.board_name),
        r.source_kind,
        esc(r.program_name),
        esc(r.compile_flags || '-O2'),
        esc(r.config_label),
        resolveFamily(r),
        r.active_cores,
        r.rounds_n,
        r.solo_ms,
        r.hwm_ms,
        r.hwm_if,
        (r.hwm_ms * gamma).toFixed(3),
        esc(r.created_at),
      ].join(','),
    )
    .join('\n')
  downloadFile('\uFEFF' + hd + body, `${systemDocId.value}_Traceability_Matrix.csv`, 'text/csv;charset=utf-8;')
}

function openPrintableHtmlReport() {
  const b = primaryBoardHsi.value
  const dm = DAL_META[dalLevel.value]
  const nowStr = new Date().toLocaleString('zh-CN')
  const escHtml = (s: unknown) =>
    String(s ?? '')
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')

  const html = `<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8" />
<title>${escHtml(systemDocId.value)} - 机载多核处理器适航符合性辅助评估报告 (AC 20-193 / DO-178C / DO-254)</title>
<style>
  body { font-family: "Microsoft YaHei", "PingFang SC", sans-serif; color: #0f172a; margin: 28px 36px; line-height: 1.55; font-size: 12.5px; }
  .doc-hd { border-bottom: 3px solid #164e3f; padding-bottom: 12px; margin-bottom: 16px; display: flex; justify-content: space-between; align-items: flex-end; }
  .doc-hd h1 { font-size: 19px; margin: 0 0 4px; color: #0f172a; }
  .doc-hd .sub { font-size: 12px; color: #475569; }
  .badge { background: #164e3f; color: #fff; padding: 4px 10px; border-radius: 3px; font-weight: 700; font-size: 12px; }
  .meta-grid { display: grid; grid-template-columns: repeat(2, 1fr); gap: 6px 18px; background: #f8fafc; border: 1px solid #cbd5e1; padding: 10px 14px; margin-bottom: 16px; font-size: 12px; }
  h2 { font-size: 14.5px; color: #164e3f; border-left: 4px solid #164e3f; padding-left: 8px; margin: 18px 0 8px; }
  table { width: 100%; border-collapse: collapse; margin-bottom: 14px; font-size: 11.5px; }
  th, td { border: 1px solid #cbd5e1; padding: 5px 7px; text-align: left; vertical-align: top; }
  th { background: #f1f5f9; font-weight: 700; }
  .num { text-align: right; font-family: Consolas, monospace; }
  .pass { color: #166534; font-weight: 700; }
  .cond { color: #92400e; font-weight: 700; }
  .fail { color: #991b1b; font-weight: 700; }
  .sig-box { display: grid; grid-template-columns: repeat(3, 1fr); gap: 16px; margin-top: 24px; padding-top: 12px; border-top: 1px solid #cbd5e1; font-size: 12px; }
  .print-bar { background: #eef6f2; border: 1px solid #9bd0bc; padding: 8px 12px; margin-bottom: 16px; display: flex; justify-content: space-between; align-items: center; }
  .print-bar button { background: #164e3f; color: #fff; border: none; padding: 6px 14px; border-radius: 3px; cursor: pointer; font-weight: 700; }
  @media print { .print-bar { display: none; } body { margin: 12mm; } }
</style>
</head>
<body>
  <div class="print-bar">
    <span>提示：点击右侧按钮可直接打印或另存为正式归档 PDF 文件（打印时此提示栏自动隐藏）。</span>
    <button onclick="window.print()">🖨️ 打印 / 另存为 PDF</button>
  </div>
  <div class="doc-hd">
    <div>
      <h1>机载多核处理器 (MCP) 干扰归因与实时适航符合性辅助评估报告</h1>
      <div class="sub">依据标准：FAA AC 20-193 / EASA AMC 20-193 · RTCA DO-178C (§6.3.4.f / Table A-5 & A-7) · RTCA DO-254 (§6.2 HSI / §11.2)</div>
    </div>
    <div class="badge">${escHtml(systemDocId.value)} · ${escHtml(dalLevel.value.replace('_', ' '))}</div>
  </div>
  <div class="meta-grid">
    <div><strong>受评机载子系统：</strong>${escHtml(subsystemName.value)}</div>
    <div><strong>研制保证等级：</strong>${escHtml(dm.label)} (${escHtml(dm.failureRate)})</div>
    <div><strong>系统架构与验证策略：</strong>${archStyle.value === 'IMA_ARINC653' ? 'IMA 分区架构 (ARINC 653)' : '联邦式多核控制器'} / ${verifApproach.value === 'STRESS_ENVELOPE' ? '最坏干扰应力包络法' : '固定共驻任务配置法'}</div>
    <div><strong>审定安全系数与预算基准：</strong>γ_safety = ${safetyGamma.value}× · 分区预算基准 = ${partitionBudgetFactor.value}× T_solo</div>
    <div><strong>目标 MCP 硬件平台：</strong>${b ? escHtml(`${b.model} (${b.soc_name}, ${b.uarch}, ${b.cpu_cores}核, 共享${b.llc_level} ${b.llc_kb}KB)`) : '未关联'}</div>
    <div><strong>生成日期与样本基数：</strong>${escHtml(nowStr)} · 共 ${evidenceRows.value.length} 条实验证据（纯实板 ${liveOnlyCount.value} 条）</div>
  </div>

  <h2>1. 适航符合性目标逐项核查矩阵 (AC 20-193 / DO-178C / DO-254)</h2>
  <table>
    <thead><tr><th>编号</th><th>适航标准条款</th><th>符合性目标要求</th><th>核查状态</th><th>实测数据取证摘要</th><th>审定闭环/整改措施</th></tr></thead>
    <tbody>
      ${complianceObjectives.value
        .map(
          (o) => `<tr>
        <td><b>${escHtml(o.id)}</b></td>
        <td>${escHtml(o.stdRef)}</td>
        <td>${escHtml(o.title)}</td>
        <td class="${o.status === 'PASS' ? 'pass' : o.status === 'CONDITIONAL' ? 'cond' : 'fail'}">${escHtml(o.statusLabel)}</td>
        <td>${escHtml(o.evidenceSummary)}</td>
        <td>${escHtml(o.closingAction)}</td>
      </tr>`,
        )
        .join('')}
    </tbody>
  </table>

  <h2>2. 候选共享硬件通道、关联施压测试结果与硬件取证状态 (AC 20-193)</h2>
  <table>
    <thead><tr><th>通道ID</th><th>候选硬件通道</th><th>DO-254 硬件单元</th><th>关联测试与硬件取证状态</th><th class="num">平均 IF</th><th class="num">最坏 HWM IF</th><th class="num">对应 +ΔT</th><th>评估结论与架构隔离参考</th></tr></thead>
    <tbody>
      ${channelEvidenceTable.value.channels
        .map(
          (c) => `<tr>
        <td><b>${escHtml(c.acId)}</b></td>
        <td>${escHtml(c.name)}</td>
        <td>${escHtml(c.do254Unit)}</td>
        <td>${c.totalCount} 条 · ${escHtml(c.hwProofLabel)}</td>
        <td class="num">${c.covered ? c.meanIf + '×' : '—'}</td>
        <td class="num ${c.severityClass === 'SEVERE' ? 'fail' : ''}">${c.covered ? c.maxHwmIf + '×' : '未测'}</td>
        <td class="num">${c.covered ? '+' + c.maxNetMs + 'ms' : '—'}</td>
        <td><b>${escHtml(c.severityLabel)}</b>：${escHtml(c.mitigationRule)}</td>
      </tr>`,
        )
        .join('')}
    </tbody>
  </table>

  <h2>3. 机载软件功能多核 WCET 审定包络与分区裕度核算表 (DO-178C §6.3.4.f)</h2>
  <table>
    <thead><tr><th>软件功能</th><th class="num">证据数(R)</th><th>编译</th><th class="num">T_solo</th><th class="num">WCET_obs</th><th class="num">IF_max</th><th class="num">WCET_cert (×${safetyGamma.value})</th><th class="num">分区预算</th><th class="num">时限余量</th><th>结论</th></tr></thead>
    <tbody>
      ${softwareWcetTable.value
        .map(
          (w) => `<tr>
        <td><b>${escHtml(w.programName)}</b></td>
        <td class="num">${w.sampleRecords} (R=${w.maxRounds})</td>
        <td><code>${escHtml(w.optFlags)}</code></td>
        <td class="num">${w.soloMs}ms</td>
        <td class="num">${w.wcetObsMs}ms</td>
        <td class="num">${w.ifMax}×</td>
        <td class="num"><b>${w.wcetCertMs}ms</b></td>
        <td class="num">${w.allocBudgetMs}ms</td>
        <td class="num ${w.compliant ? 'pass' : 'fail'}">${w.slackMs >= 0 ? '+' : ''}${w.slackMs}ms (${w.slackPct}%)</td>
        <td class="${w.compliant ? 'pass' : 'fail'}">${w.compliant ? 'PASS' : 'EXCEEDED'}</td>
      </tr>`,
        )
        .join('')}
    </tbody>
  </table>

  <h2>4. 实验证据双向追溯清单 (DO-178C §6.4 Table A-7 · Top 30 最坏记录)</h2>
  <table>
    <thead><tr><th>证据 UID</th><th>板卡</th><th>来源</th><th>软件功能</th><th>干扰配置</th><th class="num">核数</th><th class="num">T_solo</th><th class="num">HWM</th><th class="num">HWM IF</th></tr></thead>
    <tbody>
      ${[...evidenceRows.value]
        .sort((a, b2) => b2.hwm_if - a.hwm_if)
        .slice(0, 30)
        .map(
          (r) => `<tr>
        <td><code>${escHtml(r.uid)}</code></td>
        <td>${escHtml(r.board_name)}</td>
        <td>${escHtml(r.source_kind)}</td>
        <td>${escHtml(r.program_name)}</td>
        <td>${escHtml(r.config_label)}</td>
        <td class="num">${r.active_cores}C</td>
        <td class="num">${r.solo_ms}ms</td>
        <td class="num">${r.hwm_ms}ms</td>
        <td class="num"><b>${r.hwm_if}×</b></td>
      </tr>`,
        )
        .join('')}
    </tbody>
  </table>

  <div class="sig-box">
    <div><strong>测试执行 / 工具生成：</strong>Lab-Orchestrator v0.3.0</div>
    <div><strong>软件/硬件验证工程师复核：</strong>__________________</div>
    <div><strong>适航审定代表 (DER / CVE) 会签：</strong>__________________</div>
  </div>
</body>
</html>`

  const win = window.open('', '_blank')
  if (win) {
    win.document.open()
    win.document.write(html)
    win.document.close()
  } else {
    downloadFile(html, `${systemDocId.value}_Avionics_Compliance_Report.html`, 'text/html;charset=utf-8;')
  }
}

async function copyMarkdownToClipboard() {
  try {
    await navigator.clipboard.writeText(buildMarkdownReport())
    copyMsg.value = '已复制完整 Markdown 适航辅助报告到剪贴板'
    setTimeout(() => {
      copyMsg.value = ''
    }, 3500)
  } catch {
    exportMarkdown()
  }
}
</script>

<template>
  <div class="avn-root">
    <!-- 顶部适航报告配置与一键导出控制台 -->
    <div class="avn-header-card">
      <div class="ah-top">
        <div>
          <span class="ah-eyebrow">FAA AC 20-193 (AMC 20-193) · RTCA DO-178C · RTCA DO-254</span>
          <h3>航空电子多核处理器 (MCP) 干扰归因与适航符合性辅助报告生成器</h3>
        </div>
        <div class="ah-exports">
          <button type="button" class="avn-btn primary" @click="openPrintableHtmlReport">
            🖨️ 预览 / 打印 PDF 适航报告
          </button>
          <button type="button" class="avn-btn" @click="exportMarkdown">📥 Markdown (.md)</button>
          <button type="button" class="avn-btn" @click="exportLatex">📥 LaTeX (.tex)</button>
          <button type="button" class="avn-btn" @click="exportTraceCsv">📥 追溯证据 (.csv)</button>
          <button type="button" class="avn-btn" @click="copyMarkdownToClipboard">📋 复制全文</button>
        </div>
      </div>

      <div v-if="copyMsg" class="avn-toast">{{ copyMsg }}</div>

      <!-- 审定参数配置栏 -->
      <div class="ah-cfg-grid">
        <label>
          <span>研制保证等级 (DO-178C DAL / DO-254 IDAL)</span>
          <select v-model="dalLevel">
            <option value="DAL_A">DAL A · 灾难级 (Catastrophic &lt; 10⁻⁹/fh)</option>
            <option value="DAL_B">DAL B · 危险级 (Hazardous &lt; 10⁻⁷/fh)</option>
            <option value="DAL_C">DAL C · 重大级 (Major &lt; 10⁻⁵/fh)</option>
            <option value="DAL_D">DAL D · 轻微级 (与高 DAL 共驻多核)</option>
          </select>
        </label>
        <label>
          <span>机载系统架构形态</span>
          <select v-model="archStyle">
            <option value="IMA_ARINC653">IMA 综合模块化航电 (ARINC 653 时空分区)</option>
            <option value="FEDERATED_MCP">联邦式多核航电控制单元 (Federated LRU)</option>
          </select>
        </label>
        <label>
          <span>AC 20-193 §6.5 验证方法</span>
          <select v-model="verifApproach">
            <option value="STRESS_ENVELOPE">最坏干扰应力包络限界法 (Worst-Case Envelope)</option>
            <option value="FIXED_CORUN">固定预期驻留任务共跑法 (Intended Final Config)</option>
          </select>
        </label>
        <label title="WCET_cert = WCET_obs × γ_safety，覆盖未观测微架构流水线状态裕度">
          <span>审定安全裕度系数 γ</span>
          <input v-model.number="safetyGamma" type="number" min="1.0" max="2.5" step="0.05" />
        </label>
        <label title="分配分区时间窗基准 = 单核基线 T_solo × 该倍数，用于核算 DO-178C §6.3.4f 时限余量">
          <span>分区预算基准 (×T_solo)</span>
          <input v-model.number="partitionBudgetFactor" type="number" min="1.2" max="8.0" step="0.1" />
        </label>
        <label>
          <span>报告文档编号</span>
          <input v-model="systemDocId" />
        </label>
      </div>

      <!-- 顶部审计状态总览条 -->
      <div class="ah-audit-banner">
        <div class="aab-stat ok">
          <span>✓ 自动满足目标</span>
          <strong>{{ overallAuditStats.pass }} / {{ overallAuditStats.total }}</strong>
        </div>
        <div class="aab-stat warn">
          <span>⚠ 需配置固化/隔离</span>
          <strong>{{ overallAuditStats.cond }} 项</strong>
        </div>
        <div class="aab-stat err">
          <span>✗ 待补测/超限整改</span>
          <strong>{{ overallAuditStats.action }} 项</strong>
        </div>
        <div class="aab-dal-note">
          <strong>{{ DAL_META[dalLevel].label }} 审定要点：</strong>{{ DAL_META[dalLevel].objCodeReq }}
        </div>
      </div>
    </div>

    <!-- 报告五大部分分层页签切换 -->
    <div class="avn-tabs">
      <button type="button" :class="{ active: activeSecTab === 'objectives' }" @click="activeSecTab = 'objectives'">
        ① 符合性目标核查矩阵 ({{ complianceObjectives.length }}项)
      </button>
      <button type="button" :class="{ active: activeSecTab === 'channels' }" @click="activeSecTab = 'channels'">
        ② 干扰通道表征与缓解 (AC 20-193)
      </button>
      <button type="button" :class="{ active: activeSecTab === 'wcet_margins' }" @click="activeSecTab = 'wcet_margins'">
        ③ 软件 WCET 与分区预算 (DO-178C §6.3.4f)
      </button>
      <button type="button" :class="{ active: activeSecTab === 'hsi_do254' }" @click="activeSecTab = 'hsi_do254'">
        ④ 硬件拓扑与 HSI 取证 (DO-254)
      </button>
      <button type="button" :class="{ active: activeSecTab === 'traceability' }" @click="activeSecTab = 'traceability'">
        ⑤ 实验证据链双向追溯 ({{ evidenceRows.length }}条)
      </button>
    </div>

    <!-- Section 1: 十大符合性目标矩阵 -->
    <div v-if="activeSecTab === 'objectives'" class="avn-panel">
      <div class="avn-tbl-wrap">
        <table class="avn-tbl">
          <thead>
            <tr>
              <th style="width: 72px">目标编号</th>
              <th style="width: 175px">适航标准条款</th>
              <th style="width: 220px">符合性核查目标</th>
              <th style="width: 135px">自动审计结论</th>
              <th>基于当前实验数据的取证摘要</th>
              <th>审定闭环建议 / 整改要求</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="obj in complianceObjectives" :key="obj.id">
              <td class="mono"><strong>{{ obj.id }}</strong></td>
              <td class="mono-sm">{{ obj.stdRef }}</td>
              <td><strong>{{ obj.title }}</strong></td>
              <td>
                <span class="st-pill" :class="obj.status">{{ obj.statusLabel }}</span>
              </td>
              <td>{{ obj.evidenceSummary }}</td>
              <td class="action-td">{{ obj.closingAction }}</td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>

    <!-- Section 2: AC 20-193 候选硬件通道与关联施压测试/PMU取证状态 -->
    <div v-else-if="activeSecTab === 'channels'" class="avn-panel">
      <div class="avn-tbl-wrap">
        <table class="avn-tbl">
          <thead>
            <tr>
              <th>通道 ID</th>
              <th>AC 20-193 候选硬件通道</th>
              <th>DO-254 硬件结构</th>
              <th>关联施压测试与硬件取证状态</th>
              <th class="num">平均 IF</th>
              <th class="num">P95 IF</th>
              <th class="num">最坏 HWM IF</th>
              <th class="num">对应 +ΔT</th>
              <th>评估结论与架构隔离参考</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="ch in channelEvidenceTable.channels" :key="ch.acId">
              <td class="mono"><strong>{{ ch.acId }}</strong></td>
              <td><strong>{{ ch.name }}</strong></td>
              <td>{{ ch.do254Unit }}</td>
              <td>
                <div class="mono">关联 {{ ch.totalCount }} 条 (同构 {{ ch.directCount }})</div>
                <small :class="ch.pmuVerified ? 'txt-ok' : 'muted'">{{ ch.hwProofLabel }}</small>
              </td>
              <td class="num mono">{{ ch.covered ? `${ch.meanIf}×` : '—' }}</td>
              <td class="num mono">{{ ch.covered ? `${ch.p95If}×` : '—' }}</td>
              <td class="num mono" :class="{ 'txt-err': ch.severityClass === 'SEVERE' }">
                <strong>{{ ch.covered ? `${ch.maxHwmIf}×` : '未覆盖' }}</strong>
              </td>
              <td class="num mono">{{ ch.covered ? `+${ch.maxNetMs}ms` : '—' }}</td>
              <td>
                <span class="sev-tag" :class="ch.severityClass">{{ ch.severityLabel }}</span>
                <div class="mit-txt">{{ ch.mitigationRule }}</div>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>

    <!-- Section 3: DO-178C §6.3.4f 软件功能 WCET 裕度核算 -->
    <div v-else-if="activeSecTab === 'wcet_margins'" class="avn-panel">
      <div class="avn-tbl-wrap">
        <table class="avn-tbl">
          <thead>
            <tr>
              <th>机载受测软件功能</th>
              <th class="num">证据数 (轮次)</th>
              <th>编译参数</th>
              <th class="num">单核基线 T_solo</th>
              <th class="num">实测高水位 WCET_obs</th>
              <th class="num">最坏减速 IF_max</th>
              <th class="num">审定上界 WCET_cert (×{{ safetyGamma }})</th>
              <th class="num">分区预算 ({{ partitionBudgetFactor }}×)</th>
              <th class="num">审定时限余量 Slack</th>
              <th>符合性判定</th>
              <th>触发极值的最坏工况与追溯 UID</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="w in softwareWcetTable" :key="w.programName">
              <td><strong>{{ w.programName }}</strong></td>
              <td class="num mono">{{ w.sampleRecords }} (R={{ w.maxRounds }})</td>
              <td class="mono"><code>{{ w.optFlags }}</code></td>
              <td class="num mono">{{ w.soloMs }} ms</td>
              <td class="num mono">{{ w.wcetObsMs }} ms</td>
              <td class="num mono">{{ w.ifMax }}×</td>
              <td class="num mono"><strong>{{ w.wcetCertMs }} ms</strong></td>
              <td class="num mono">{{ w.allocBudgetMs }} ms</td>
              <td class="num mono" :class="w.compliant ? 'txt-ok' : 'txt-err'">
                <strong>{{ w.slackMs >= 0 ? '+' : '' }}{{ w.slackMs }} ms ({{ w.slackPct }}%)</strong>
              </td>
              <td>
                <span class="st-pill" :class="w.compliant ? 'PASS' : 'ACTION_REQ'">
                  {{ w.compliant ? '✓ PASS' : '✗ EXCEEDED' }}
                </span>
              </td>
              <td class="mono-sm">{{ w.worstScenario }}</td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>

    <!-- Section 4: DO-254 COTS MCP 硬件共享拓扑与 HSI 取证 -->
    <div v-else-if="activeSecTab === 'hsi_do254'" class="avn-panel">
      <div v-if="targetBoardsHsi.length === 0" class="avn-empty">暂无开发板硬件拓扑取证记录。</div>
      <div v-else class="hsi-grid">
        <div v-for="b in targetBoardsHsi" :key="b.id" class="hsi-card">
          <div class="hsi-hd">
            <strong>{{ b.name }} — {{ b.model }}</strong>
            <span>证据记录 {{ b.record_count }} 条 · 拓扑完整度 {{ b.topology_completion_pct }}%</span>
          </div>
          <div class="hsi-kv-grid">
            <div><span>SoC 芯片型号</span><strong>{{ b.soc_name }}</strong></div>
            <div><span>指令集 / 微架构</span><strong>{{ b.arch }} · {{ b.uarch }} ({{ b.cpu_cores }} 核)</strong></div>
            <div><span>一级私有缓存</span><strong>L1I {{ b.l1i_kb }}KB / L1D {{ b.l1d_kb }}KB (行宽 {{ b.line_size_b }}B)</strong></div>
            <div><span>二级私有缓存</span><strong>{{ b.private_l2_kb > 0 ? `${b.private_l2_kb} KB / 核` : '无独立私有 L2（直连共享 L2）' }}</strong></div>
            <div><span>片上共享末级缓存 (LLC)</span><strong>共享 {{ b.llc_level }} · {{ b.llc_kb }} KB ({{ b.llc_ways }} 路组相联)</strong></div>
            <div><span>MMU / 页表与 TLB</span><strong>{{ b.page_size_b }}B 页 · {{ b.l2_tlb_spec }}</strong></div>
            <div><span>片上一致性互连结构</span><strong>{{ b.interconnect_name }} ({{ b.coherency_protocol }})</strong></div>
            <div><span>主存颗粒与 Bank 几何</span><strong>{{ b.dram_type }} · {{ b.dram_geometry }}</strong></div>
            <div>
              <span>时钟定频与热状态 (HSI)</span>
              <strong :class="b.governor === 'performance' ? 'txt-ok' : 'txt-warn'">
                governor={{ b.governor || '未探测' }} ({{ b.freq_mhz }}/{{ b.max_freq_mhz }} MHz) · {{ b.temp_c ?? '—' }}°C
              </strong>
            </div>
            <div><span>操作系统内核环境</span><strong>{{ b.kernel }} ({{ b.is_rt_kernel ? 'PREEMPT_RT 实时内核' : '标准抢占内核' }})</strong></div>
          </div>
        </div>
      </div>
    </div>

    <!-- Section 5: DO-178C Table A-7 原始实验证据双向追溯矩阵 -->
    <div v-else class="avn-panel">
      <div class="avn-tbl-wrap" style="max-height: 440px">
        <table class="avn-tbl">
          <thead>
            <tr>
              <th>证据唯一标识 UID</th>
              <th>硬件平台</th>
              <th>采集引擎</th>
              <th>受测软件功能</th>
              <th>并发干扰配置方案与核摘要</th>
              <th class="num">活跃干扰核</th>
              <th class="num">轮次 R</th>
              <th class="num">T_solo</th>
              <th class="num">WCET_obs (HWM)</th>
              <th class="num">HWM IF</th>
              <th class="num">WCET_cert (×{{ safetyGamma }})</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="r in [...evidenceRows].sort((a, b) => b.hwm_if - a.hwm_if).slice(0, 80)" :key="r.uid">
              <td class="mono-sm"><code>{{ r.uid }}</code></td>
              <td>{{ r.board_name }}</td>
              <td>{{ r.source_kind }}</td>
              <td><strong>{{ r.program_name }}</strong></td>
              <td class="mono-sm">{{ r.config_label }} ({{ r.core_summary }})</td>
              <td class="num mono">{{ r.active_cores }}C</td>
              <td class="num mono">{{ r.rounds_n }}</td>
              <td class="num mono">{{ r.solo_ms.toFixed(2) }}ms</td>
              <td class="num mono">{{ r.hwm_ms.toFixed(2) }}ms</td>
              <td class="num mono txt-err"><strong>{{ r.hwm_if.toFixed(2) }}×</strong></td>
              <td class="num mono"><strong>{{ (r.hwm_ms * safetyGamma).toFixed(2) }}ms</strong></td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>
  </div>
</template>

<style scoped>
.avn-root { display: flex; flex-direction: column; gap: 10px; }
.avn-header-card { background: #fbfcfd; border: 1px solid #cfd6e0; border-top: 3px solid #164e3f; border-radius: 4px; padding: 12px 14px; display: flex; flex-direction: column; gap: 10px; }
.ah-top { display: flex; justify-content: space-between; align-items: flex-start; gap: 12px; flex-wrap: wrap; }
.ah-eyebrow { font-family: Consolas, monospace; font-size: 10.5px; font-weight: 700; color: #164e3f; letter-spacing: 0.4px; }
.ah-top h3 { margin: 2px 0 0; font-size: 15px; color: #0f172a; }
.ah-exports { display: flex; gap: 6px; flex-wrap: wrap; }
.avn-btn { background: #fff; border: 1px solid #cbd5e1; color: #1e293b; padding: 5px 10px; border-radius: 4px; font-size: 11.8px; font-weight: 700; cursor: pointer; }
.avn-btn:hover { background: #f1f5f9; }
.avn-btn.primary { background: #164e3f; border-color: #164e3f; color: #fff; }
.avn-toast { background: #ecfdf5; border: 1px solid #86efac; color: #166534; padding: 5px 10px; border-radius: 3px; font-size: 12px; font-weight: 600; }

.ah-cfg-grid { display: grid; grid-template-columns: 1.35fr 1.25fr 1.25fr 0.7fr 0.8fr 1fr; gap: 8px; }
@media (max-width: 1180px) { .ah-cfg-grid { grid-template-columns: repeat(3, 1fr); } }
@media (max-width: 680px) { .ah-cfg-grid { grid-template-columns: 1fr; } }
.ah-cfg-grid label { display: flex; flex-direction: column; gap: 3px; font-size: 11px; font-weight: 700; color: #475569; }
.ah-cfg-grid select, .ah-cfg-grid input { padding: 5px 8px; border: 1px solid #cbd5e1; border-radius: 3px; font-size: 12px; font-weight: 600; color: #0f172a; background: #fff; }

.ah-audit-banner { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; background: #f3f7f5; border: 1px solid #cde0d8; border-radius: 4px; padding: 8px 11px; }
.aab-stat { display: flex; flex-direction: column; padding-right: 12px; border-right: 1px solid #cbd5e1; min-width: 96px; }
.aab-stat span { font-size: 10.8px; font-weight: 700; color: #475569; }
.aab-stat strong { font-size: 15px; font-family: Consolas, monospace; }
.aab-stat.ok strong, .txt-ok { color: #166534; }
.aab-stat.warn strong, .txt-warn { color: #92400e; }
.aab-stat.err strong, .txt-err { color: #991b1b; }
.aab-dal-note { flex: 1; min-width: 240px; font-size: 11.6px; color: #1e293b; line-height: 1.45; }

.avn-tabs { display: flex; gap: 5px; flex-wrap: wrap; background: #f1f5f9; border: 1px solid #cbd5e1; padding: 5px 8px; border-radius: 4px; }
.avn-tabs button { background: #fff; border: 1px solid #cbd5e1; color: #1e293b; padding: 5px 11px; border-radius: 3px; font-size: 12px; font-weight: 700; cursor: pointer; }
.avn-tabs button.active { background: #164e3f; border-color: #164e3f; color: #fff; }

.avn-panel { background: #fff; border: 1px solid #cfd6e0; border-radius: 4px; padding: 10px 12px; }
.avn-tbl-wrap { overflow-x: auto; overflow-y: auto; border: 1px solid #cbd5e1; border-radius: 3px; }
.avn-tbl { width: 100%; border-collapse: collapse; font-size: 11.8px; line-height: 1.45; }
.avn-tbl th, .avn-tbl td { border-bottom: 1px solid #e2e8f0; border-right: 1px solid #e2e8f0; padding: 6px 8px; vertical-align: top; }
.avn-tbl thead th { position: sticky; top: 0; background: #f1f5f9; color: #0f172a; font-weight: 700; text-align: left; white-space: nowrap; z-index: 1; }
.avn-tbl .num { text-align: right; white-space: nowrap; }
.action-td { color: #1e3a5f; font-size: 11.4px; }

.st-pill { display: inline-block; padding: 2px 7px; border-radius: 3px; font-size: 11px; font-weight: 700; white-space: nowrap; }
.st-pill.PASS { background: #dcfce7; color: #166534; border: 1px solid #86efac; }
.st-pill.CONDITIONAL { background: #fef3c7; color: #92400e; border: 1px solid #fcd34d; }
.st-pill.ACTION_REQ { background: #fee2e2; color: #991b1b; border: 1px solid #fca5a5; }

.sev-tag { display: inline-block; padding: 1px 6px; border-radius: 3px; font-size: 10.8px; font-weight: 700; margin-bottom: 3px; }
.sev-tag.SEVERE { background: #fee2e2; color: #991b1b; }
.sev-tag.MODERATE { background: #fef3c7; color: #92400e; }
.sev-tag.LOW { background: #dcfce7; color: #166534; }
.sev-tag.UNTESTED { background: #f1f5f9; color: #64748b; }
.mit-txt { font-size: 11.2px; color: #334155; }

.hsi-grid { display: flex; flex-direction: column; gap: 10px; }
.hsi-card { border: 1px solid #cbd5e1; border-radius: 4px; padding: 10px 12px; background: #fafbfc; }
.hsi-hd { display: flex; justify-content: space-between; align-items: center; padding-bottom: 7px; margin-bottom: 8px; border-bottom: 1px solid #e2e8f0; font-size: 13px; }
.hsi-hd span { font-size: 11.5px; color: #475569; }
.hsi-kv-grid { display: grid; grid-template-columns: repeat(2, 1fr); gap: 7px 16px; font-size: 12px; }
@media (max-width: 820px) { .hsi-kv-grid { grid-template-columns: 1fr; } }
.hsi-kv-grid div { display: flex; flex-direction: column; gap: 2px; background: #fff; border: 1px solid #e2e8f0; padding: 6px 9px; border-radius: 3px; }
.hsi-kv-grid span { font-size: 10.8px; color: #64748b; font-weight: 600; }

.mono { font-family: Consolas, ui-monospace, monospace; }
.mono-sm { font-family: Consolas, ui-monospace, monospace; font-size: 11px; color: #334155; }
.avn-empty { padding: 24px; text-align: center; color: #64748b; }
</style>
