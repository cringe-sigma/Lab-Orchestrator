<script setup lang="ts">
import { ref, computed, onMounted, onUnmounted } from 'vue'
import { useUserStore } from '../store'

const userStore = useUserStore()

const demoVideoRef = ref<HTMLVideoElement | null>(null)
const videoAvailable = ref(true)

type CatKey = 'ALL' | 'C1' | 'C2' | 'C3' | 'C4' | 'C5'
const activeCat = ref<CatKey>('ALL')
const viewMode = ref<'list' | 'single'>('list')
const selectedOpId = ref<string>('op01')
const activeExpStage = ref<number>(0) // 0 = show all 7 stages, 1..7 = focus stage

interface OperationManualItem {
  id: string
  code: string
  cat: 'C1' | 'C2' | 'C3' | 'C4' | 'C5'
  catLabel: string
  title: string
  routeTo: any
  routeLabel: string
  imgSrc: string
  goal: string
  steps: Array<{ action: string; detail: string }>
  keyTip: string
}

const categories: Array<{ key: CatKey; label: string; count: number }> = [
  { key: 'ALL', label: '全部功能点', count: 18 },
  { key: 'C1', label: 'I. 设备纳管与跨天排期', count: 4 },
  { key: 'C2', label: 'II. 七步决策与逐核争用', count: 4 },
  { key: 'C3', label: 'III. 源码/@param与汇编CFG', count: 3 },
  { key: 'C4', label: 'IV. 拓扑/PMU/批跑/多板协同', count: 4 },
  { key: 'C5', label: 'V. 时序分析/科研图/CLI与治理', count: 3 },
]

const operationItems: OperationManualItem[] = [
  // ==================== C1: 设备纳管与跨天排期 (4) ====================
  {
    id: 'op01',
    code: 'OP.01',
    cat: 'C1',
    catLabel: 'I. 设备纳管与跨天排期',
    title: '实验总控台与在线开发板遥测巡检',
    routeTo: '/dashboard',
    routeLabel: '打开总控台 →',
    imgSrc: '/manual/op01_dashboard.png',
    goal: '一屏掌握实验室全部嵌入式开发板的在线状态、排他占用锁、累计实验记录数及硬件环境基线。',
    steps: [
      { action: '查看顶部四格态势卡', detail: '核对在线开发板台数、当前排他锁定数、累计争用实验记录与活跃预约数；悬停可查看分项统计。' },
      { action: '核验目标板硬件基线', detail: '在板卡卡片上确认 CPU 核数（如 4 核 aarch64）、共享 LLC 容量（1024 KiB）、performance 定频策略与核心温度（< 65°C）。' },
      { action: '一键进入子工作台', detail: '点击板卡上的「进入争用实验」「SSH 终端」或「批量批跑」直达对应模块并自动选中该开发板。' },
    ],
    keyTip: '连接异常采用零重试快速熔断策略（retries = 0），失败即刻返回明确原因，不阻塞界面。',
  },
  {
    id: 'op02',
    code: 'OP.02',
    cat: 'C1',
    catLabel: 'I. 设备纳管与跨天排期',
    title: 'SSH 自动纳管、接入体检向导与在线终端',
    routeTo: '/boards',
    routeLabel: '打开开发板管理 →',
    imgSrc: '/manual/op02_boards_ssh.png',
    goal: '自动从服务器 ~/.ssh/config 同步维护开发板清单，提供免密连通体检、手动硬件探测与浏览器 Web SSH 终端。',
    steps: [
      { action: '自动同步或向导新增', detail: '点击「同步 SSH 配置」自动导入 ~/.ssh/config 主机，或点击「新板接入向导」分步配置 IP、端口、密钥并完成连通体检。' },
      { action: '实时探测微架构参数', detail: '点击板卡行「探测遥测」，自动读取远端 lscpu / sysfs 获取核数、LLC 容量、当前主频、结温与外部 LoadAvg。' },
      { action: '开启在线 SSH / 排他锁管理', detail: '点击「SSH 终端」在浏览器内交互操作板端命令行；实测运行期间系统自动挂起后台轮询静默锁，防止监控抖动污染计时。' },
    ],
    keyTip: '若板端存在高外部进程负载（LoadAvg ≥ 0.8），实验台顶栏会自动亮起预警链接辅助清理。',
  },
  {
    id: 'op03',
    code: 'OP.03',
    cat: 'C1',
    catLabel: 'I. 设备纳管与跨天排期',
    title: '横向全时段排期日历与跨天 ±1h 滑动预约',
    routeTo: '/calendar',
    routeLabel: '打开排期日历 →',
    imgSrc: '/manual/op03_calendar_crossday.png',
    goal: '支持小团队多人共用多块开发板时的无冲突时段预约，全时段展示当天 00:00–24:00 并支持跨午夜平滑拖拽。',
    steps: [
      { action: '浏览当天 00:00–24:00 横向泳道', detail: '每一行对应一块开发板，默认居中对齐当天完整 24 小时（48 个半小时时间格），直观查看空闲与已约时段。' },
      { action: '左右滑动 ±1h 检视跨天预约', detail: '使用触控板、在刻度尺滚动滚轮或点击右上「‹ 前日 23:00 / 当天 00:00–24:00 / 次日 01:00 ›」，平滑滑入相邻天 1 小时窗口。' },
      { action: '拖拽选区创建预约', detail: '在任意开发板泳道上横向拖选时间格（支持跨 00:00 / 24:00 跨天拖选），填写实验说明确认后即可锁定该时段。' },
    ],
    keyTip: '也可在左侧导航「时段预约 (/bookings)」中按列表查看、取消或提前释放自己的预约记录。',
  },
  {
    id: 'op04',
    code: 'OP.04',
    cat: 'C1',
    catLabel: 'I. 设备纳管与跨天排期',
    title: '跨端/公网 HTTPS 连接与 Alt+D 专业术语词典',
    routeTo: '/contention',
    routeLabel: '体验全局工具 →',
    imgSrc: '/manual/op04_glossary_public.png',
    goal: '支持校外/跨设备随时通过公网 HTTPS 访问本机实验台，并内置快捷键随查随看的计算机体系结构与实时系统词典。',
    steps: [
      { action: '获取校外公网与局域网链接', detail: '点击顶栏「跨端/公网连接」，一键复制当前活跃的 Cloudflare 公网 HTTPS 地址或局域网地址，手机/异地电脑免装客户端直连。' },
      { action: '快捷键 Alt+D 呼出当前页词典', detail: '在任意界面按下 Alt+D（或点击顶栏「实时/体系结构词典」），自动高亮筛出当前页面出现的专业名词（如 LLC、MSHR、dTLB、WCET、干扰通道）。' },
      { action: '分类检索标准计算机术语', detail: '在词典抽屉中按关键词或分类检索词条定义、物理量纲及在本实验平台中的观测位置，按 Esc 即可关闭。' },
    ],
    keyTip: '词典全部采用计算机体系结构与嵌入式实时系统通用标准术语，便于新成员快速上手。',
  },

  // ==================== C2: 七步决策与逐核争用 (4) ====================
  {
    id: 'op05',
    code: 'OP.05',
    cat: 'C2',
    catLabel: 'II. 七步决策与逐核争用',
    title: '七步非强制实验流程：测试框架范式与板卡物理标尺',
    routeTo: '/contention',
    routeLabel: '打开七步决策台 →',
    imgSrc: '/manual/op05_step1_frameworks.png',
    goal: '用清晰的 7 步非强制流程引导（①框架范式 → ⑦配对实测）串联实验设计决策，任意步骤均可自由点选跳转。',
    steps: [
      { action: 'STEP 1 选择多核测试框架范式', detail: '在 MuCoTest 异构高覆盖、TIM 单/多通道解耦、PolyRhythm 极限压测、Slow & Steady 反预取稳态、真实多任务混部五种框架间点击套用。' },
      { action: 'STEP 2 核对板卡存储层次物理标尺', detail: '点击流程条「2 板卡标尺」，对照当前板卡 C_LLC 标尺（64B Cache Line → 4KiB Page → 0.5×/1×/2×C_LLC）确认工作集分界点。' },
      { action: '实时对照底部四核编排总览表', detail: '主画布下方常驻「当前多核编排与共享干扰通道总览表」，同步汇总 CPU 0~3 的角色、负载模式、参数与涉及通道。' },
    ],
    keyTip: '顶部「快捷操作 ▾」可按需展开单行步骤快捷按钮，熟练后也可直接操作左侧四列网格栏。',
  },
  {
    id: 'op06',
    code: 'OP.06',
    cat: 'C2',
    catLabel: 'II. 七步决策与逐核争用',
    title: '任意 CPU 角色分配、真实/合成对称切换与干扰通道区分',
    routeTo: '/contention',
    routeLabel: '配置逐核角色 →',
    imgSrc: '/manual/op06_step3_core_roles.png',
    goal: '打破“固定 CPU 0 被测、其余核只能跑合成脚本”的限制：任意物理核均可做被测或干扰，每个核均支持真实程序或合成原语。',
    steps: [
      { action: '自由指定被测核与并发核数', detail: '在 STEP 3 矩阵（或悬停左栏任意核心点击「设为被测」）将 ★被测计时核迁至任意 CPU，或一键套用 1+1 单通道隔离、1+2 未饱和、角色互换模板。' },
      { action: '逐核切换「真实 | 合成」负载模式', detail: '每个激活的 CPU 核心均配备「真实 | 合成」二态开关：被测核可跑合成探针反向摸底通道，干扰核也可跑真实 C 基准或板端进程。' },
      { action: '区分核上负载与共享干扰通道特性', detail: '左栏采用四列对齐网格配置各核应用参数，每核底部单行派生其触及的共享硬件干扰通道（dTLB / Shared LLC / 总线/MC / DRAM行）。' },
    ],
    keyTip: '干扰通道是跨核并发访问同一硬件资源产生的争用特性，与单个 CPU 核心或其上应用并不等价。',
  },
  {
    id: 'op07',
    code: 'OP.07',
    cat: 'C2',
    catLabel: 'II. 七步决策与逐核争用',
    title: '程序库多标签检索、板卡适配预检与目标干扰通道反查选库',
    routeTo: '/contention',
    routeLabel: '体验适配选库 →',
    imgSrc: '/manual/op07_lib_compat_step5.png',
    goal: '帮助实验人员快速选出在当前板卡/OS 上已验证通过的程序，并按目标硬件瓶颈反查应注入的干扰库。',
    steps: [
      { action: '展开「选库▾」按标签与收藏筛选', detail: '支持按程序名、作者/基准组、算法类型、@param 参数个数、影响共享资源及 ★星标收藏即时过滤程序库。' },
      { action: '查看本板实测状态与适配隐患提示', detail: '每款程序自动标注在本板上的「✓已跑 / ○未跑」状态，悬停提示 malloc 动态分配、大页映射、VA≠PA 地址对齐等适配注意事项。' },
      { action: '在 STEP 5 按干扰通道反查注入', detail: '按 LLC 容量、MC 带宽队列、DRAM 行缓冲、dTLB 页表、MOESI 一致性五类共享瓶颈，一键向单核或全部后台核注入合成原语或真实共跑程序。' },
    ],
    keyTip: '点击「★ 三核正交异构组合 (LLC+Row+TLB)」可一键配齐覆盖片上缓存、页表与片外行缓冲的正交压力组。',
  },
  {
    id: 'op08',
    code: 'OP.08',
    cat: 'C2',
    catLabel: 'II. 七步决策与逐核争用',
    title: 'C_LLC 归一化参数范围标尺与争用方案保存/团队共享',
    routeTo: '/contention',
    routeLabel: '管理争用方案 →',
    imgSrc: '/manual/op08_step6_schemes.png',
    goal: '科学选定工作集、步长、占空比与读写模式甜点区间，并将高价值争用配置沉淀为团队可复用的共享方案。',
    steps: [
      { action: '点击 STEP 6 四维交互参数标尺', detail: '在工作集（≤0.5×LLC / ★1×LLC / ★2×LLC / ⚠≥4×LLC 易饱和）、步长（★64B / 256B / ★4096B / ★8192B）、占空比与模式标尺上点击即可同步赋参。' },
      { action: '保存单点或批量套件方案', detail: '点击顶栏「保存」，命名并打标签保存当前四核配置（含被测核参数、各干扰核负载及自定义 C 代码），勾选即可公开分享至全平台。' },
      { action: '从方案库一键载入或送入批跑', detail: '打开顶栏「方案库」，在「全部 / 我的方案 / 团队共享 / 官方预设」间筛选，一键回填单测台或整套追加至批量扫描队列。' },
    ],
    keyTip: '左栏每核右上角点击「重置」即可立即恢复当前原语在该开发板 LLC 容量下的微架构 ★推荐取值。',
  },

  // ==================== C3: 源码/@param与汇编CFG (3) ====================
  {
    id: 'op09',
    code: 'OP.09',
    cat: 'C3',
    catLabel: 'III. 源码/@param与汇编CFG',
    title: 'C 代码 @param 标签动态调参与源码级控制流图 (CFG) 可视化',
    routeTo: '/contention',
    routeLabel: '打开源码与CFG →',
    imgSrc: '/manual/op09_source_param_cfg.png',
    goal: '通过轻量级代码注释标签实现 C 基准程序的参数化复用，并自动解析生成直观的源码基本块控制流图与访存几何图解。',
    steps: [
      { action: '使用 @param 注释声明可调宏参数', detail: '在 C 代码 #define 行末尾添加 // @param [min..max] step=... 或 enum(...)，界面自动识别并渲染滑块/下拉框控件，修改控件即实时改写宏值。' },
      { action: '左右双栏差异高亮在线定制', detail: '切换至「源码与 CFG 图解」，左侧锁定参考模板，右侧在线修改循环体（支持一键跳转程序库另存为新基准程序）。' },
      { action: '交互检视源码级 Fig.1 风格 CFG', detail: '下方自动生成入口块、嵌套循环回边（Loop Depth 高亮）、访存热点基本块与出口块结构图，直观理解程序访存拓扑。' },
    ],
    keyTip: '参数标签条内置「+插入示例标签」快捷菜单，无需手记语法即可为任意 C 循环打标签。',
  },
  {
    id: 'op10',
    code: 'OP.10',
    cat: 'C3',
    catLabel: 'III. 源码/@param与汇编CFG',
    title: '实板 GCC 多级优化 (-O0~-Ofast) 与 ARM64 汇编 2D CFG A↔B 对比',
    routeTo: '/contention',
    routeLabel: '对比 GCC 目标码 →',
    imgSrc: '/manual/op10_gcc_asm_cfg_ab.png',
    goal: '从微架构数据通路与二维分支控制流图两个层面，直观对比代码修改前后或不同 GCC 优化等级下的编译目标码行为变化。',
    steps: [
      { action: '自选 A/B 对比版本与编译优化参数', detail: '点击被测核「目标码」，可选择「编辑前原版 ↔ 修改稿」「同代码 -O0 ↔ -O3」「向量化开/关」或自由指定两侧代码、@param 参数与 GCC flags。' },
      { action: '实板提取真实 ARMv8-A 汇编与机器码', detail: '点击「实板 GCC 提取 A↔B」，SSH 调用板端 gcc -S / objdump -d 编译反汇编，自动统计代码体积、总指令数、栈溢出 [sp]、访存比与 NEON SIMD 指令数。' },
      { action: '切换架构通路图 / 2D 汇编 CFG / 实板配对实测', detail: '在「架构通路与映射图」「汇编 CFG 控制流图（含 A⇒B 基本块拓扑演化桥）」间切换，并可点击「实板 A↔B 配对争用实测」检验单核优化是否被多核争用抵消。' },
    ],
    keyTip: '2D 汇编 CFG 用颜色与角标显式区分栈帧访存块、NEON 128-bit 向量主环与分裂标量余数收尾分支。',
  },
  {
    id: 'op11',
    code: 'OP.11',
    cat: 'C3',
    catLabel: 'III. 源码/@param与汇编CFG',
    title: '完整 C11 同步测量源码 ↔ ARM64 汇编双栏对照与原语图解库',
    routeTo: '/contention',
    routeLabel: '检视完整汇编 →',
    imgSrc: '/manual/op11_full_c_arm64_asm.png',
    goal: '全白盒公开平台生成的每一行板端 pthread_barrier 三相测量 C11 源码及对应 ARM64 汇编，支持手工覆写下发。',
    steps: [
      { action: '查看完整 C11 ↔ ARM64 汇编双栏高亮', detail: '在「源码与 CFG 图解」切至「完整 C11 ↔ ARM64 汇编」，点击「实板 gcc -O2 -S 提取汇编」，左 C11 右汇编同步高亮关键词与工作集/步长参数值。' },
      { action: '手工定制完整 C11 源码下发编译', detail: '切至「完整 C11 定制」勾选启用手工覆写，可直接深度修改底层绑核、屏障或内联汇编逻辑并下发至板端 /dev/shm 编译运行。' },
      { action: '查阅九类干扰原语机理图解库', detail: '切至「原语机理图解库」，逐一切换检视 Cache、Memory、RowBuffer、TLB、指针追踪、原子总线锁、dc civac 汇编等 9 类原语的冲击机理图示。' },
    ],
    keyTip: '所有板端编译与临时二进制均位于内存盘 /dev/shm，零 SD 卡闪存写入损耗且彻底消除磁盘 I/O 抖动。',
  },

  // ==================== C4: 拓扑/PMU/批跑/多板协同 (4) ====================
  {
    id: 'op12',
    code: 'OP.12',
    cat: 'C4',
    catLabel: 'IV. 拓扑/PMU/批跑/多板协同',
    title: '交互式片上存储拓扑、五级资源使用度对比与 PMU 主从争用树',
    routeTo: '/contention',
    routeLabel: '打开存储拓扑与PMU →',
    imgSrc: '/manual/op12_topology_pmu_degrees.png',
    goal: '依据有效缓存行足迹与跨页步长，精细呈现不同工作负载在 dTLB、Shared LLC、互连总线与 DRAM 行缓冲上的五级使用程度差异。',
    steps: [
      { action: '一键切换五类典型争用对比场景', detail: '在「存储拓扑与 PMU」顶部点击「三核异构 / 仅压 LLC / 仅压 dTLB / 仅压总线 / 仅压 DRAM」，观察拓扑区块色阶、连线粗细与右侧矩阵表的即时分化。' },
      { action: '点击拓扑节点高亮路径与单通道注入', detail: '点击 SVG 中任意物理核或硬件层可高亮其访存路径；右侧对齐矩阵表支持对任意层一键执行「单核」追加或「三核」隔离压测。' },
      { action: '对照 PMU 三线表与主从总线事务争用树', detail: '下半区默认展示「PMU 硬件计数器 Solo vs 并发对比表」，点击标签可切至 CAST-32A「主从总线架构 (SI/NSI) 与事务争用树」，并支持「实时标定 | 运行快照」切换。' },
    ],
    keyTip: '五级低饱和学术色阶（<15% 微弱虚线 → 轻度 → 中度 → 高度 → ≥80% 饱和）让空闲通道与瓶颈通道一目了然。',
  },
  {
    id: 'op13',
    code: 'OP.13',
    cat: 'C4',
    catLabel: 'IV. 拓扑/PMU/批跑/多板协同',
    title: 'M×N 批量参数矩阵无人值守扫描与五维参数敏感度剖析',
    routeTo: { path: '/contention', query: { tab: 'batch' } },
    routeLabel: '打开批量矩阵扫描 →',
    imgSrc: '/manual/op13_batch_matrix.png',
    goal: '在板端单次编译构建工作池，自动化连续跑完 M 款受测基准 × N 组干扰参数梯度矩阵，系统揭示参数敏感度规律。',
    steps: [
      { action: '左栏基于本板适配预检多选 M 款受测程序', detail: '点击「一键本板适配预检」，按「★本板首选 零隐患」「✓本板已跑过」或目标共享资源快速勾选多款受测基准程序（支持追加板端命令行程序）。' },
      { action: '右栏一键组装 N 组五维扫描或正交队列', detail: '点击「+预设(7)」「+正交(10)」「+核数」「+工作集」「+步长」「+占空比」「+读写」或从方案库导入套件，快速构建干扰队列。' },
      { action: '启动批跑并检视二维热力矩阵与时限箱线图', detail: '点击「▶ 启动批跑」，实时刷新 M×N 减速色阶矩阵、可调 D_max 截止期达标统计、箱线分布及五维参数单因子影响曲线。' },
    ],
    keyTip: '批跑队列可直接点击「保存/分享至平台」沉淀为标准回归测试套件。',
  },
  {
    id: 'op14',
    code: 'OP.14',
    cat: 'C4',
    catLabel: 'IV. 拓扑/PMU/批跑/多板协同',
    title: '小预算多核异构争用测试套件自动调参合成',
    routeTo: { path: '/contention', query: { tab: 'autotune' } },
    routeLabel: '打开异构套件调参 →',
    imgSrc: '/manual/op14_autotune_suite.png',
    goal: '在有限实板评估预算内，利用按原语分组并行遗传 + 双工作点未饱和对比补全，自动合成高覆盖可复用异构争用套件。',
    steps: [
      { action: '设定搜索策略、训练基准与评估预算', detail: '选择「MuCoTest 异构高覆盖套件」「TIM 通道耦合寻优」「PolyRhythm GA」或「Slow & Steady SA」，设定评估预算 B、套件规模 K 与每轮采样次数。' },
      { action: '实时追踪演化收敛轨迹与覆盖率指标', detail: '启动实板调参（或回放实测样本），查看几何平均减速峰值收敛包络、四原语分布信息熵、可观测场景覆盖率与参数掩蔽率。' },
      { action: '一键流转 Top-K 优选异构配置', detail: '生成的 Top-K 异构测试套件支持逐条展开四核参数图解、一键保存至平台方案库、回填单测台精测或整套送入批量台跨程序验证。' },
    ],
    keyTip: '分组隔离演化可有效避免高带宽连续写过早淘汰 dTLB 页表与 DRAM 跨行冲突配置。',
  },
  {
    id: 'op15',
    code: 'OP.15',
    cat: 'C4',
    catLabel: 'IV. 拓扑/PMU/批跑/多板协同',
    title: '多板协同实时流水线场景编排（SLAM / 舱驾一体 / VIO）',
    routeTo: { path: '/contention', query: { tab: 'multiboard' } },
    routeLabel: '打开多板协同编排 →',
    imgSrc: '/manual/op15_multiboard_slam.png',
    goal: '支持多块树莓派（或单板分时硬件在环 + 公开权威数据集数字孪生）协同编排真实行业 DAG 流水线，评估跨节点端到端截止期余量。',
    steps: [
      { action: '选择三大行业实时多核协同场景', detail: '内置 Autoware 激光-视觉 SLAM 感知规划链（串行 3 阶段）、车载「舱驾一体」混合关键级中央计算（Fork-Join）与 EuRoC 双目 VIO 边缘回环。' },
      { action: '为各阶段绑定物理开发板与背景争用强度', detail: '点击 DAG 节点卡片，自由指定每个阶段绑定的在线开发板（支持多板并行或单块树莓派分时硬件在环实测）、受测程序、GCC 优化等级与背景干扰源。' },
      { action: '执行协同实测并对照双轨因果甘特瀑布图', detail: '点击「▶ 执行多板协同实测」，自动对比 Solo 理想链与多核争用膨胀链相对于端到端截止期 D_E2E 的余量（Slack）并定位主瓶颈阶段。' },
    ],
    keyTip: '数据融合 ROS 2 Real-Time WG (autoware_reference_system)、KITTI Odometry 与 SD-VBS 实测基准标定。',
  },

  // ==================== C5: 时序分析/科研图/CLI与治理 (3) ====================
  {
    id: 'op16',
    code: 'OP.16',
    cat: 'C5',
    catLabel: 'V. 时序分析/科研图/CLI与治理',
    title: '时序分布双游标测距、十字准星 (X,Y) 读数与 WCET 瓶颈分析台',
    routeTo: { path: '/contention', query: { tab: 'analytics' } },
    routeLabel: '打开 WCET 瓶颈分析 →',
    imgSrc: '/manual/op16_wcet_analytics.png',
    goal: '提供对标工业实时验证软件的左表右图联动检视、精确十字准星读数、A/B 双游标卡尺测距与多核时间轴缩放分析。',
    steps: [
      { action: '移动十字准星读取精确 (X, Y) 并点击锁定双游标', detail: '在分布直方图、平滑包络、ECDF 或逐轮轨迹图上移动鼠标即时显示当前 X 毫秒与对应 Y 值；点击任意两点锁定游标 A/B 自动给出时差 Δt 与倍率。' },
      { action: '勾选多组记录同轴叠绘 ECDF 与轨迹', detail: '在下方学术三线表中勾选多组实验记录，即可在同一时间横轴上叠绘不同干扰方案的累积分布（CDF）与逐轮波动包络。' },
      { action: '阶段耗时构成分解与 1×~4× 缩放多核时间轴', detail: '在「WCET 分布与瓶颈分析」模块检视单核基线、各共享通道争用停顿与尾部抖动的分层占比，以及 PMU 事件速率饱和回归拐点。' },
    ],
    keyTip: '顶部「时限」下拉框支持切换 1.5× / 2.0× / 2.5× / 3.5× T_solo 实时截止期倍率，即时核算时限余量（MET / MISS）。',
  },
  {
    id: 'op17',
    code: 'OP.17',
    cat: 'C5',
    catLabel: 'V. 时序分析/科研图/CLI与治理',
    title: '实验数据总库、多维交叉透视表与十类科研图表导出',
    routeTo: { path: '/contention', query: { tab: 'workbook' } },
    routeLabel: '打开数据与科研图表 →',
    imgSrc: '/manual/op17_workbook_charts.png',
    goal: '一站式汇聚全平台单点实测与批量扫描记录，支持多维筛选、分组透视汇总及论文级矢量图与 LaTeX 三线表导出。',
    steps: [
      { action: '八维条件筛选、标星精选与多方案并排对比', detail: '按受测程序、主导干扰通道、激活核数、减速分档、显著性状态筛选实板记录，支持星标收藏及最多 6 组方案并排差分对比。' },
      { action: '十类科研图表一键切换与全屏检视', detail: '在四图联排总览、参数敏感度、簇状柱图+HWM须线、趋势折线、箱线散点、二维热力图、多通道雷达图、耗时堆叠、ECDF、帕累托前沿间自由切换。' },
      { action: '导出矢量 SVG / 2×高清 PNG / CSV / LaTeX 三线表', detail: '右上角直接导出高清矢量 SVG 或 2× PNG 插图；在「散点图与数据导出」子页一键生成论文 booktabs LaTeX 三线表代码与复现脚本。' },
    ],
    keyTip: '默认展示纯实板真实测量记录，也可按需勾选「叠加内置示例数据」进行教学演示对比。',
  },
  {
    id: 'op18',
    code: 'OP.18',
    cat: 'C5',
    catLabel: 'V. 时序分析/科研图/CLI与治理',
    title: 'Linux CLI (lab-ctl) 终端、脚本流水线、AI 诊断与权限审计',
    routeTo: { path: '/contention', query: { tab: 'cli' } },
    routeLabel: '打开命令行与治理 →',
    imgSrc: '/manual/op18_linux_cli.png',
    goal: '打通图形界面与原生 Linux 命令行工具链，并配套多步自动化脚本实验、大模型负载诊断与团队 RBAC 权限治理。',
    steps: [
      { action: '实时复制等价命令与运行 lab-ctl 交互终端', detail: '在「命令行与汇编」顶部实时复制与当前 GUI 完全等价的 lab-ctl、板端 gcc+taskset+perf 命令，或在下方 Web 终端直接执行 primitives / gen-asm / run / ledger。' },
      { action: '通用脚本实验与 Gemini AI 节点负载诊断', detail: '在「通用脚本实验 (/experiments)」编排多步 Shell 自动化流程（高危命令双重确认）；在「节点负载诊断 (/ai-agent)」调用大模型排查板端异常占用进程。' },
      { action: 'RBAC 权限申请审批与全链路操作审计', detail: '普通成员可在「权限矩阵 (/permissions)」发起功能/管理权限申请（说明理由），管理员在「成员管理 (/admin)」一键审批并查阅全部实测下发审计日志。' },
    ],
    keyTip: '所有用户账号、争用方案、预约排期、权限申请与实测指标均持久化存储于后端 SQLite 数据库（lab_orchestrator.db）。',
  },
]

interface ExperimentStageItem {
  stageNo: number
  badge: string
  title: string
  routeLabel: string
  routeTo: any
  imgSrc: string
  actionSummary: string
  observedEffect: string
  metricsHighlight: string
}

const fullExperimentStages: ExperimentStageItem[] = [
  {
    stageNo: 1,
    badge: 'STAGE 01',
    title: '开发板环境体检与存储层次物理标尺标定',
    routeLabel: '在实测台查看 STEP 2 →',
    routeTo: '/contention',
    imgSrc: '/manual/exp01_board_ruler.png',
    actionSummary:
      '确认目标板 Pi4-CortexA72 在线空闲（4 核 Cortex-A72，定频 performance 1800MHz，结温 34.1°C < 65°C，内存盘 /dev/shm 充足），并在实验流程「2 板卡标尺」核定本板共享末级缓存容量 C_LLC = 1024 KiB。',
    observedEffect:
      '物理标尺明确给出缓存行（64 B）、操作系统页（4096 B）、缓存内工作点（512 KiB）、LLC 满载边界（1024 KiB）与穿透 LLC 直击 DRAM 工作点（2048 KiB）。',
    metricsHighlight: '4 Cores @ 1800MHz · C_LLC = 1024 KiB · 34.1°C',
  },
  {
    stageNo: 2,
    badge: 'STAGE 02',
    title: '套用 MuCoTest 异构框架、选配实板已验证 BFS 图遍历与三相协议',
    routeLabel: '在实测台查看 STEP 7 →',
    routeTo: '/contention',
    imgSrc: '/manual/exp02_hetero_protocol.png',
    actionSummary:
      '套用 MuCoTest 异构框架；在 ★CPU 0「选库▾」选择本板 ✓已跑验证的真实基准 bfs_csr_traverse（稀疏图 CSR 广度优先遍历，2048 KiB，8 次迭代，-O2）；后台三核部署正交异构压力（CPU 1: Cache 连续写 1024K/+64B；CPU 2: DRAM 行缓冲随机跨行 2048K/+8192B；CPU 3: TLB 跨页访问 2048K/+4096B），设定 6 轮配对并勾选 PMU。',
    observedEffect:
      'STEP 7 协议图清晰确认每轮连续执行 Phase I Solo 单核隔离 → Phase II 空转屏障开销 O → Phase III 四核屏障同步并发，从端到端耗时中无偏剥离净多核争用延迟 ΔT。',
    metricsHighlight: '★CPU 0: bfs_csr_traverse (2048K) vs 3-Core Hetero (Cache+Row+TLB)',
  },
  {
    stageNo: 3,
    badge: 'STAGE 03',
    title: '片上存储拓扑五级资源使用度与主从总线交集树预检',
    routeLabel: '查看存储拓扑与PMU →',
    routeTo: '/contention',
    imgSrc: '/manual/exp03_topo_master_slave.png',
    actionSummary:
      '在下发实测前切至「存储拓扑与 PMU」，检视四核并发访存路径在 dTLB、Shared LLC、一致性互连总线与 DRAM 行缓冲上的负载耦合度，并展开下半区「主从总线架构与事务争用树」。',
    observedEffect:
      '拓扑与事务树精准标定 4 个并发智能发起端（cpu0..cpu3）在共享组件集 {bus1, llc, bus2, mem1} 上发生多通道交汇，其中 bus1（缓存一致性互连）为首交串行化瓶颈，Shared LLC 与 DRAM 行缓冲均进入高度争用区。',
    metricsHighlight: '共享交集 {bus1, llc, bus2, mem1} · 首交瓶颈 bus1',
  },
  {
    stageNo: 4,
    badge: 'STAGE 04',
    title: '下发树莓派 4B 实板 6 轮三相屏障配对测量与双游标精测',
    routeLabel: '查看实测时序数据 →',
    routeTo: '/contention',
    imgSrc: '/manual/exp04_live_timing_result.png',
    actionSummary:
      '点击右上「▶ 下发实测」，平台自动锁定 Pi4-CortexA72 静默后台巡检，通过 SSH 在板端 /dev/shm 编译运行 6 轮三相屏障同步测量与独立后置 perf PMU 采样，并在分布直方图上点击锁定 A/B 双游标。',
    observedEffect:
      '实板测得 bfs_csr_traverse 单核基线 T_solo = 31.48 ms（极低抖动），而在三核异构争用下并发均值飙升至 T_corun = 148.51 ms（4.72× 减速），实测最坏 WCET 达 148.82 ms（4.74×），扣除 0.41 ms 同步开销后净争用延迟 ΔT = +116.63 ms（+370.54%，t = 786.18，p < 0.0001），严重超出 2.0×T_solo（62.95 ms）实时截止期（余量 -85.87 ms MISS）！',
    metricsHighlight: 'T_solo 31.48ms → T_corun 148.51ms (4.72×) · ΔT +116.63ms (+370.5%)',
  },
  {
    stageNo: 5,
    badge: 'STAGE 05',
    title: '多场景同轴经验累积分布 (ECDF) 阶梯叠绘对比',
    routeLabel: '查看多组 ECDF 叠绘 →',
    routeTo: '/contention',
    imgSrc: '/manual/exp05_ecdf_overlay.png',
    actionSummary:
      '在「时序与数据」下方记录表中勾选本次 BFS 三核异构实测与历史对照组（计算密集型 disparity_sad 及 CPU 2 指针探针实测），切换上方视图至「累积 CDF」。',
    observedEffect:
      '同轴 ECDF 图直观揭示不同访存特征程序在相同多核硬件上的脆弱度差异：计算局部性强的 disparity_sad 仅右移 +1.89%（53.75→54.76 ms），而跨页随机间接寻址的 bfs_csr_traverse 发生 4.72× 剧烈右移且 P95 置信半宽仅 0.27%（稳态高度收敛）。',
    metricsHighlight: 'disparity (+1.89%) vs bfs_csr_traverse (+370.54%, P95 CI ±0.27%)',
  },
  {
    stageNo: 6,
    badge: 'STAGE 06',
    title: '切换「运行快照」核验实测 PMU 性能计数器归因变化',
    routeLabel: '查看实测 PMU 归因 →',
    routeTo: '/contention',
    imgSrc: '/manual/exp06_live_pmu_snapshot.png',
    actionSummary:
      '切回「存储拓扑与 PMU」，将右上角数据源切换为「运行快照」，对照「PMU 硬件计数器 Solo vs 并发对比表」中的五项微架构指标增幅。',
    observedEffect:
      'PMU 归因清晰解释了 4.72× 减速的物理根源：CPU 0 每指令周期 CPI 从 0.82 恶化至 3.87（+371.8%），LLC 缺失率从 12.4% 升至 70.3%（+466.9%），LLC MPKI 从 3.6 增至 17.32，总线活跃比升至 60.9%，dTLB 页表遍历 MPKI 激增 +1631.8%（0.22 → 3.81）。',
    metricsHighlight: 'CPI 0.82→3.87 (+372%) · LLC Miss 12.4%→70.3% · dTLB +1632%',
  },
  {
    stageNo: 7,
    badge: 'STAGE 07',
    title: '实验数据总库汇总、十类科研矢量图表与论文三线表归档',
    routeLabel: '打开数据总库与图表 →',
    routeTo: { path: '/contention', query: { tab: 'workbook' } },
    imgSrc: '/manual/exp07_workbook_export.png',
    actionSummary:
      '进入「实验数据与科研图表」，本次树莓派 4B 实测记录已自动归档入库；切换四图联排总览、多通道雷达图与箱线分布图，一键导出矢量 SVG 插图、CSV 原始轮次数据与 LaTeX booktabs 三线表。',
    observedEffect:
      '完成“设备体检 → 逐核编排 → 拓扑/目标码预检 → 实板三相精测 → 时序/PMU 归因 → 论文级图表与复现命令导出”的完整科研实验闭环。',
    metricsHighlight: '自动入库 · 支持 SVG / 2×PNG / CSV / LaTeX 三线表一键导出',
  },
]

// 视频 10 章节时间轴（与 record_full_workflow_video_v5.py 一一对应）
const demoChapters = ref([
  { time: 0.0, label: '01 设备纳管·跨天日历·词典 (00:00)' },
  { time: 13.0, label: '02 七步实验决策·框架与标尺 (00:13)' },
  { time: 21.5, label: '03 任意核角色与真实/合成切换 (00:22)' },
  { time: 26.9, label: '04 板卡适配选库与方案共享 (00:27)' },
  { time: 39.5, label: '05 源码@param与汇编CFG对比 (00:40)' },
  { time: 48.4, label: '06 存储拓扑与五级PMU使用度 (00:48)' },
  { time: 60.0, label: '07 树莓派4实板三相配对实测 (01:00)' },
  { time: 66.3, label: '08 时序双游标与WCET瓶颈分析 (01:06)' },
  { time: 76.6, label: '09 批量矩阵·自动调参·多板协同 (01:17)' },
  { time: 87.0, label: '10 科研图表·CLI·治理·用户手册 (01:27)' },
])

function jumpToChapter(sec: number) {
  const el = demoVideoRef.value
  if (!el) return
  el.currentTime = sec
  el.play().catch(() => {})
}

const filteredOps = computed(() => {
  if (activeCat.value === 'ALL') return operationItems
  return operationItems.filter((it) => it.cat === activeCat.value)
})

const displayedOps = computed(() => {
  const pool = filteredOps.value
  if (viewMode.value === 'list') return pool
  const hit = pool.find((x) => x.id === selectedOpId.value)
  return hit ? [hit] : pool.slice(0, 1)
})

const displayedExpStages = computed(() => {
  if (activeExpStage.value === 0) return fullExperimentStages
  return fullExperimentStages.filter((s) => s.stageNo === activeExpStage.value)
})

function pickCategory(cat: CatKey) {
  activeCat.value = cat
  const first = cat === 'ALL' ? operationItems[0] : operationItems.find((x) => x.cat === cat)
  if (first) selectedOpId.value = first.id
}

function focusSingleOp(op: OperationManualItem) {
  activeCat.value = op.cat
  selectedOpId.value = op.id
  viewMode.value = 'single'
}

// 统一高清放大检视灯箱（同时支持 18 张功能操作图 + 7 张全流程实验图）
interface LightboxSlide {
  code: string
  title: string
  imgSrc: string
  caption: string
}

const allLightboxSlides = computed<LightboxSlide[]>(() => [
  ...operationItems.map((o) => ({
    code: o.code,
    title: o.title,
    imgSrc: o.imgSrc,
    caption: `${o.catLabel} · ${o.goal}`,
  })),
  ...fullExperimentStages.map((e) => ({
    code: e.badge,
    title: e.title,
    imgSrc: e.imgSrc,
    caption: e.observedEffect,
  })),
])

const lightboxIdx = ref<number>(-1)
const imgLoadFailed = ref<Record<string, boolean>>({})

const activeSlide = computed(() =>
  lightboxIdx.value >= 0 && lightboxIdx.value < allLightboxSlides.value.length
    ? allLightboxSlides.value[lightboxIdx.value]
    : null,
)

function openLightboxByImg(imgSrc: string) {
  const idx = allLightboxSlides.value.findIndex((s) => s.imgSrc === imgSrc)
  if (idx >= 0) lightboxIdx.value = idx
}

function stepLightbox(delta: number) {
  if (lightboxIdx.value < 0) return
  const n = allLightboxSlides.value.length
  lightboxIdx.value = (lightboxIdx.value + delta + n) % n
}

function onKeydown(e: KeyboardEvent) {
  if (lightboxIdx.value < 0) return
  if (e.key === 'Escape') lightboxIdx.value = -1
  else if (e.key === 'ArrowRight') stepLightbox(1)
  else if (e.key === 'ArrowLeft') stepLightbox(-1)
}

onMounted(() => window.addEventListener('keydown', onKeydown))
onUnmounted(() => window.removeEventListener('keydown', onKeydown))

const liveExpSummaryRows = [
  { round: 'R1 (极值剔除)', solo: '33.07 ms', ovh: '0.00 ms', corun: '148.16 ms', net: '+115.09 ms', ifRatio: '4.48×', temp: '34.6 °C' },
  { round: 'R2 (极值剔除)', solo: '31.54 ms', ovh: '0.07 ms', corun: '148.81 ms', net: '+117.20 ms', ifRatio: '4.72×', temp: '34.6 °C' },
  { round: 'R3 (保留)', solo: '31.28 ms', ovh: '0.52 ms', corun: '148.31 ms', net: '+116.51 ms', ifRatio: '4.74×', temp: '35.0 °C' },
  { round: 'R4 (保留)', solo: '31.35 ms', ovh: '0.73 ms', corun: '148.37 ms', net: '+116.29 ms', ifRatio: '4.73×', temp: '35.0 °C' },
  { round: 'R5 (保留)', solo: '31.52 ms', ovh: '0.30 ms', corun: '148.55 ms', net: '+116.74 ms', ifRatio: '4.71×', temp: '35.5 °C' },
  { round: 'R6 (★实测 WCET)', solo: '31.76 ms', ovh: '0.08 ms', corun: '148.82 ms', net: '+116.98 ms', ifRatio: '4.69×', temp: '34.6 °C' },
]

const instrumentSpecs = [
  {
    module: '三相屏障同步计时协议',
    spec: 'CLOCK_MONOTONIC_RAW + pthread_barrier_t + CPU_SET 硬亲和性绑定',
    detail: '每轮连续测量 Phase I 单核隔离基线 T_solo、Phase II 空转屏障开销 O_sched 与 Phase III 多核并发 T_corun，内存统一预分配于 /dev/shm。',
  },
  {
    module: '净争用延迟与显著性预言机',
    spec: 'ΔT = max(0, T_corun − O_sched − T_solo) · 去极值配对 t 检验 · Bootstrap 95% CI',
    detail: '自动剔除首尾极值轮次，联合判定 p < 0.05 且相对净增幅 ≥ 3.0%，同时输出实测最坏高水位 WCET 与 P95 稳态置信区间半宽。',
  },
  {
    module: '微架构资源程度与后置 PMU',
    spec: '五级资源使用度模型 (eff_kb = ws × min(1, 64/stride)) + 独立后置 perf stat',
    detail: '主计时零 PMU 侵入；计时完成后可选独立采集 cycles / instructions / cache-misses / bus-cycles / dTLB-load-misses 并映射至主从事务树。',
  },
  {
    module: '全核对称负载与代码标签体系',
    spec: '任意核 ★被测 / 干扰 / 静默 + 真实基准 / 合成原语对称切换 + // @param 动态宏控件',
    detail: '内置 10 款跨领域 C11 基准与 9 类合成访存/ARM64 汇编原语，支持实板 GCC -O0~-Ofast 二维分支汇编 CFG 控制流图对比。',
  },
  {
    module: '排他静默锁与团队治理存储',
    spec: 'SSH 巡检静默锁 + 单次快速熔断 (retries=0) + SQLite 持久化 + RBAC 审计',
    detail: '实测期间自动暂停后台 SSH 轮询；所有账号、排期、共享争用方案、权限审批与实测轮次日志统一存储于后端 SQLite 数据库。',
  },
]
</script>

<template>
  <div class="um-shell">
    <!-- 左侧常驻结构化目录栏 -->
    <aside class="um-toc">
      <div class="um-toc-inner">
        <div class="toc-group-title">手册总目录</div>
        <a href="#sec-intro" class="toc-item">00 · 平台定位与快速入口</a>
        <a href="#sec-video" class="toc-item accent">01 · 全流程视频演示 (1080p)</a>
        <a href="#sec-experiment" class="toc-item accent">02 · 树莓派4全流程实验演示</a>
        <a href="#sec-catalog" class="toc-item">03 · 五大分类 18 项功能操作详解</a>
        <a href="#sec-specs" class="toc-item">04 · 测量协议与技术规格</a>

        <div class="toc-group-title" style="margin-top: 14px">五大功能分类直达</div>
        <a
          v-for="c in categories.slice(1)"
          :key="c.key"
          href="#sec-catalog"
          class="toc-cat-btn"
          :class="{ active: activeCat === c.key }"
          @click="pickCategory(c.key); viewMode = 'list'"
        >
          <span>{{ c.label }}</span>
          <em>{{ c.count }}</em>
        </a>

        <div class="toc-group-title" style="margin-top: 14px">18 项功能点快查</div>
        <div class="toc-op-scroll">
          <a
            v-for="op in operationItems"
            :key="op.id"
            :href="`#${op.id}`"
            class="toc-op-link"
            :class="{ active: viewMode === 'single' && selectedOpId === op.id }"
            @click="viewMode === 'single' ? focusSingleOp(op) : (activeCat = 'ALL')"
          >
            <code>{{ op.code }}</code>
            <span>{{ op.title }}</span>
          </a>
        </div>
      </div>
    </aside>

    <!-- 右侧聚焦阅读主画布 -->
    <main class="um-main">
      <!-- ==================== 00. 顶部手册导览头 ==================== -->
      <section id="sec-intro" class="um-hero">
        <div class="uh-top">
          <div>
            <span class="uh-kicker">LAB-ORCHESTRATOR · USER MANUAL &amp; END-TO-END WORKFLOW</span>
            <h1>嵌入式实时性与多核共享存储争用实验平台用户手册</h1>
            <p class="uh-lead">
              本手册按<strong>五大功能域分类详解全部 18 个功能模块的具体操作步骤</strong>，并以在线<strong>树莓派 4B（Cortex-A72）上的稀疏图遍历 <code>bfs_csr_traverse</code> 三核异构争用实测（<code>4.72×</code> 减速）</strong>完整呈现从设备体检、七步决策编排、目标码 CFG 与存储拓扑预检，到实板三相配对测量、PMU 归因及论文图表导出的全流程效果，同时配套 <strong>1080p 中文字幕全流程演示视频</strong>。
            </p>
          </div>
          <div class="uh-actions">
            <template v-if="userStore.isLoggedIn">
              <router-link to="/contention" class="um-btn primary">进入逐核争用实测台 →</router-link>
              <router-link to="/dashboard" class="um-btn">总控台</router-link>
              <router-link :to="{ path: '/contention', query: { tab: 'batch' } }" class="um-btn">批量矩阵扫描</router-link>
              <router-link :to="{ path: '/contention', query: { tab: 'workbook' } }" class="um-btn">数据与科研图</router-link>
            </template>
            <template v-else>
              <router-link to="/login" class="um-btn primary">登录实验工作台 →</router-link>
            </template>
          </div>
        </div>

        <div class="uh-metrics-bar">
          <div><strong>5 大功能分类</strong><span>设备排期 / 七步单测 / 源码CFG / 拓扑批跑多板 / 分析导出治理</span></div>
          <div><strong>18 项逐点操作图解</strong><span>每项均配实机高清截图、分步操作说明与一键路由直达</span></div>
          <div><strong>7 阶段实板闭环实验</strong><span>树莓派 4B 实测 T_solo 31.48ms → T_corun 148.51ms (4.72×)</span></div>
          <div><strong>10 章节 1080p 演示录像</strong><span>内嵌中文字幕、章节秒级跳转与离线 MP4 下载</span></div>
        </div>
      </section>

      <!-- ==================== 01. 全流程高清演示视频 (直接展示、章节秒跳) ==================== -->
      <section v-if="videoAvailable" id="sec-video" class="um-section">
        <div class="ums-head">
          <div>
            <span class="ums-no">SECTION 01</span>
            <h2>全流程功能操作与树莓派 4B 实板实验视频展示（1080p · 中文字幕）</h2>
          </div>
          <div class="ums-tools">
            <a
              href="/demo/lab_orchestrator_demo.mp4?v=5"
              download="Lab_Orchestrator_Full_Workflow_Demo_1080p.mp4"
              class="um-btn"
            >
              下载 1080p MP4 视频
            </a>
          </div>
        </div>

        <div class="video-chapters">
          <button
            v-for="ch in demoChapters"
            :key="ch.label"
            type="button"
            class="vc-chip"
            @click="jumpToChapter(ch.time)"
          >
            {{ ch.label }}
          </button>
        </div>

        <div class="video-stage">
          <video
            ref="demoVideoRef"
            controls
            preload="metadata"
            poster="/demo/demo_poster.png?v=5"
            src="/demo/lab_orchestrator_demo.mp4?v=5"
            class="video-player"
            @error="videoAvailable = false"
          ></video>
        </div>
      </section>

      <!-- ==================== 02. 全流程实板实验效果演示 (7 阶段完整闭环) ==================== -->
      <section id="sec-experiment" class="um-section">
        <div class="ums-head">
          <div>
            <span class="ums-no">SECTION 02 · END-TO-END LIVE EXPERIMENT</span>
            <h2>全流程实验效果演示：树莓派 4B 稀疏图遍历三核异构共享存储争用实测</h2>
          </div>
          <div class="ums-tools">
            <div class="stage-filter">
              <button
                type="button"
                :class="{ active: activeExpStage === 0 }"
                @click="activeExpStage = 0"
              >
                全流程连贯展示 (7阶段)
              </button>
              <button
                v-for="st in fullExperimentStages"
                :key="st.stageNo"
                type="button"
                :class="{ active: activeExpStage === st.stageNo }"
                @click="activeExpStage = st.stageNo"
              >
                阶段 {{ st.stageNo }}
              </button>
            </div>
          </div>
        </div>

        <!-- 实板实验关键结果三线摘要带 -->
        <div class="exp-kpi-strip">
          <div class="eks-cell">
            <span>实测硬件靶机</span>
            <strong>Pi4-CortexA72 (1800MHz)</strong>
            <small>4核 · C_LLC = 1024 KiB · 峰值结温 35.5°C</small>
          </div>
          <div class="eks-cell">
            <span>单核隔离基线 T<sub>solo</sub></span>
            <strong>31.48 ms</strong>
            <small>同步空转开销 O = 0.41 ms</small>
          </div>
          <div class="eks-cell warn">
            <span>三核异构并发 T<sub>corun</sub></span>
            <strong>148.51 ms (4.72×)</strong>
            <small>实测最坏 WCET = 148.82 ms (4.74×)</small>
          </div>
          <div class="eks-cell danger">
            <span>净多核争用延迟 ΔT</span>
            <strong>+116.63 ms (+370.5%)</strong>
            <small>t = 786.18 · p &lt; 0.0001 (显著 ≥3%)</small>
          </div>
          <div class="eks-cell">
            <span>稳态收敛与 PMU 归因</span>
            <strong>P95 CI 半宽 ±0.27%</strong>
            <small>CPI +372% · LLC Miss 70.3% · dTLB +1632%</small>
          </div>
        </div>

        <!-- 7 阶段图文闭环流水线 -->
        <div class="exp-timeline">
          <article
            v-for="st in displayedExpStages"
            :key="st.stageNo"
            class="exp-stage-card"
          >
            <div class="esc-left">
              <div class="esc-head">
                <span class="esc-badge">{{ st.badge }}</span>
                <h3>{{ st.title }}</h3>
              </div>

              <div class="esc-block">
                <strong>执行操作</strong>
                <p>{{ st.actionSummary }}</p>
              </div>

              <div class="esc-block effect">
                <strong>实测观察效果与定量结论</strong>
                <p>{{ st.observedEffect }}</p>
              </div>

              <div class="esc-foot">
                <code class="esc-metric">{{ st.metricsHighlight }}</code>
                <div class="esc-btns">
                  <button type="button" class="um-link" @click="openLightboxByImg(st.imgSrc)">
                    放大高清截图 ⊕
                  </button>
                  <router-link v-if="userStore.isLoggedIn" :to="st.routeTo" class="um-link strong">
                    {{ st.routeLabel }}
                  </router-link>
                </div>
              </div>
            </div>

            <div class="esc-shot" @click="openLightboxByImg(st.imgSrc)">
              <img :src="st.imgSrc" :alt="st.title" loading="lazy" />
              <div class="shot-bar">
                <span>{{ st.badge }} · 树莓派 4B 实机运行快照</span>
                <span>点击放大</span>
              </div>
            </div>
          </article>
        </div>

        <!-- 6 轮原始配对采样三线表 -->
        <div class="exp-table-wrap">
          <div class="etw-title">
            <strong>附表：本次全流程实测 6 轮三相屏障配对采样原始台账（首尾极值自动剔除后配对 t 检验）</strong>
            <span>受测程序：★CPU 0 bfs_csr_traverse (2048 KiB, -O2) · 后台：CPU 1 Cache 1024K + CPU 2 RowBuffer 2048K + CPU 3 TLB 2048K</span>
          </div>
          <table class="um-clean-table">
            <thead>
              <tr>
                <th>采样轮次</th>
                <th class="num">Phase I 单核 T<sub>solo</sub></th>
                <th class="num">Phase II 空转开销 O</th>
                <th class="num">Phase III 并发 T<sub>corun</sub></th>
                <th class="num">净争用延迟 ΔT</th>
                <th class="num">减速比 IF</th>
                <th class="num">SoC 结温</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="r in liveExpSummaryRows" :key="r.round">
                <td><strong>{{ r.round }}</strong></td>
                <td class="num">{{ r.solo }}</td>
                <td class="num">{{ r.ovh }}</td>
                <td class="num"><strong>{{ r.corun }}</strong></td>
                <td class="num accent">{{ r.net }}</td>
                <td class="num">{{ r.ifRatio }}</td>
                <td class="num">{{ r.temp }}</td>
              </tr>
            </tbody>
          </table>
        </div>
      </section>

      <!-- ==================== 03. 五大分类 18 项功能操作详解 ==================== -->
      <section id="sec-catalog" class="um-section">
        <div class="ums-head">
          <div>
            <span class="ums-no">SECTION 03 · CATEGORIZED FEATURE &amp; OPERATION GUIDE</span>
            <h2>五大功能分类与 18 项功能点操作详解</h2>
          </div>
          <div class="ums-tools">
            <div class="view-switch">
              <button type="button" :class="{ active: viewMode === 'list' }" @click="viewMode = 'list'">
                分类图文清单 ({{ filteredOps.length }})
              </button>
              <button type="button" :class="{ active: viewMode === 'single' }" @click="viewMode = 'single'">
                单功能点精读
              </button>
            </div>
          </div>
        </div>

        <!-- 分类筛选条 -->
        <div class="cat-tabs">
          <button
            v-for="c in categories"
            :key="c.key"
            type="button"
            :class="{ active: activeCat === c.key }"
            @click="pickCategory(c.key)"
          >
            {{ c.label }} <em>({{ c.count }})</em>
          </button>
        </div>

        <!-- 单功能点模式下的编号快切条 -->
        <div v-if="viewMode === 'single'" class="op-sub-pills">
          <button
            v-for="op in filteredOps"
            :key="op.id"
            type="button"
            :class="{ active: selectedOpId === op.id }"
            @click="selectedOpId = op.id"
          >
            {{ op.code }} · {{ op.title.slice(0, 12) }}
          </button>
        </div>

        <!-- 功能点操作卡片流 -->
        <div class="op-list">
          <article
            v-for="op in displayedOps"
            :id="op.id"
            :key="op.id"
            class="op-card"
          >
            <div class="opc-shot" @click="openLightboxByImg(op.imgSrc)">
              <img
                v-if="!imgLoadFailed[op.id]"
                :src="op.imgSrc"
                :alt="`${op.code} ${op.title}`"
                loading="lazy"
                @error="imgLoadFailed[op.id] = true"
              />
              <div v-else class="shot-fallback">{{ op.code }} · {{ op.title }}</div>
              <div class="shot-bar">
                <span>{{ op.code }} · {{ op.catLabel }}</span>
                <span>点击放大原图 ⊕</span>
              </div>
            </div>

            <div class="opc-body">
              <div class="opc-top">
                <div class="opc-titles">
                  <span class="opc-code">{{ op.code }}</span>
                  <span class="opc-cat">{{ op.catLabel }}</span>
                  <h3>{{ op.title }}</h3>
                </div>
                <router-link v-if="userStore.isLoggedIn" :to="op.routeTo" class="um-btn sm primary">
                  {{ op.routeLabel }}
                </router-link>
              </div>

              <p class="opc-goal">{{ op.goal }}</p>

              <ol class="opc-steps">
                <li v-for="(st, sIdx) in op.steps" :key="sIdx">
                  <span class="step-idx">{{ sIdx + 1 }}</span>
                  <div>
                    <strong>{{ st.action }}：</strong>
                    <span>{{ st.detail }}</span>
                  </div>
                </li>
              </ol>

              <div class="opc-tip">
                <strong>要点提示：</strong>{{ op.keyTip }}
              </div>
            </div>
          </article>
        </div>
      </section>

      <!-- ==================== 04. 底层测量协议、C11 槽位规范与技术规格 ==================== -->
      <section id="sec-specs" class="um-section">
        <div class="ums-head">
          <div>
            <span class="ums-no">SECTION 04 · PROTOCOL &amp; SPECIFICATIONS</span>
            <h2>底层测量协议、自定义 C11 接口槽位与平台技术规格</h2>
          </div>
        </div>

        <table class="um-clean-table">
          <thead>
            <tr>
              <th style="width: 185px">核心子系统</th>
              <th style="width: 310px">关键机制与技术规格</th>
              <th>工程实现细节</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="sp in instrumentSpecs" :key="sp.module">
              <td><strong>{{ sp.module }}</strong></td>
              <td class="mono-td">{{ sp.spec }}</td>
              <td>{{ sp.detail }}</td>
            </tr>
          </tbody>
        </table>

        <details class="um-fold" style="margin-top: 16px">
          <summary>展开查看自定义 C11 / ARMv8-A 内联汇编代码预置变量槽位规范</summary>
          <div class="um-fold-body">
            <p>
              在「逐核存储争用实测 → 源码与 CFG 图解」或自定义原语中编写 C11 代码片段时，平台已自动分配 64B 缓存行对齐内存并处理防死代码消除，您可直接使用以下变量与标签：
            </p>
            <pre class="um-code"><code>#define STRIDE_B 64 // @param enum(64,256,4096,8192) default=64 unit="B" label="访问步长"
/* 被测核预置变量：uint8_t *vbuf (已对齐缓冲区), size_t vlen (字节长度), volatile uint64_t checksum */
/* 干扰核预置变量：uint8_t *buf  (已对齐缓冲区), size_t len  (字节长度), volatile uint64_t sink     */
for (size_t off = 0; off + 64 &lt;= len; off += STRIDE_B) {
    buf[off] = (uint8_t)(buf[off] + 1U);
    sink += buf[off];
}</code></pre>
          </div>
        </details>
      </section>
    </main>

    <!-- ==================== 1080p 高清截图放大灯箱 ==================== -->
    <div v-if="activeSlide" class="um-lightbox" @click.self="lightboxIdx = -1">
      <div class="ulb-dialog">
        <div class="ulb-head">
          <div>
            <code>{{ activeSlide.code }}</code>
            <strong>{{ activeSlide.title }}</strong>
          </div>
          <div class="ulb-controls">
            <button type="button" @click="stepLightbox(-1)">← 上一张</button>
            <span>{{ lightboxIdx + 1 }} / {{ allLightboxSlides.length }}</span>
            <button type="button" @click="stepLightbox(1)">下一张 →</button>
            <button type="button" class="close" @click="lightboxIdx = -1">关闭 Esc</button>
          </div>
        </div>
        <div class="ulb-img-wrap">
          <img :src="activeSlide.imgSrc" :alt="activeSlide.title" />
        </div>
        <div class="ulb-foot">{{ activeSlide.caption }}</div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.um-shell {
  display: grid;
  grid-template-columns: 248px minmax(0, 1fr);
  min-height: calc(100vh - 42px);
  background: #ffffff;
  color: #1e293b;
}

/* 左侧常驻目录栏 */
.um-toc {
  background: #f8fafc;
  border-right: 1px solid #e3e9f0;
  padding: 16px 14px;
}
.um-toc-inner {
  position: sticky;
  top: 56px;
  display: flex;
  flex-direction: column;
  gap: 3px;
  max-height: calc(100vh - 76px);
}
.toc-group-title {
  font-size: 10.5px;
  font-weight: 700;
  color: #64748b;
  letter-spacing: 0.4px;
  padding: 4px 6px;
  text-transform: uppercase;
}
.toc-item {
  font-size: 12px;
  font-weight: 600;
  color: #334155;
  text-decoration: none;
  padding: 5px 8px;
  border-radius: 3px;
}
.toc-item:hover {
  background: #edf2f7;
  color: #0f172a;
}
.toc-item.accent {
  color: #2f5568;
  font-weight: 700;
}
.toc-cat-btn {
  display: flex;
  justify-content: space-between;
  align-items: center;
  font-size: 11.5px;
  color: #475569;
  text-decoration: none;
  padding: 4px 8px;
  border-radius: 3px;
}
.toc-cat-btn em {
  font-style: normal;
  font-family: 'Consolas', monospace;
  font-size: 10.5px;
  color: #64748b;
}
.toc-cat-btn:hover,
.toc-cat-btn.active {
  background: #e7eff6;
  color: #1e293b;
  font-weight: 700;
}
.toc-op-scroll {
  overflow-y: auto;
  display: flex;
  flex-direction: column;
  gap: 2px;
  padding-right: 2px;
  scrollbar-width: thin;
}
.toc-op-link {
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 3.5px 6px;
  border-radius: 3px;
  text-decoration: none;
  font-size: 11px;
  color: #526071;
}
.toc-op-link code {
  font-family: 'Consolas', monospace;
  font-size: 10px;
  color: #2f5568;
  flex-shrink: 0;
}
.toc-op-link span {
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.toc-op-link:hover,
.toc-op-link.active {
  background: #edf2f7;
  color: #0f172a;
}

/* 右侧主阅读区 */
.um-main {
  max-width: 1160px;
  padding: 22px 32px 48px;
  display: flex;
  flex-direction: column;
  gap: 32px;
}

.um-hero {
  border-bottom: 1px solid #e2e8f0;
  padding-bottom: 20px;
}
.uh-top {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  gap: 24px;
  flex-wrap: wrap;
}
.uh-top > div:first-child {
  flex: 1;
  min-width: 320px;
}
.uh-kicker {
  font-family: 'Consolas', monospace;
  font-size: 11px;
  font-weight: 700;
  color: #2f5568;
  letter-spacing: 0.5px;
}
.um-hero h1 {
  font-size: 21px;
  font-weight: 700;
  color: #0f172a;
  margin: 4px 0 8px;
}
.uh-lead {
  font-size: 13px;
  line-height: 1.65;
  color: #475569;
  margin: 0;
}
.uh-actions {
  display: flex;
  gap: 8px;
  flex-wrap: wrap;
  flex-shrink: 0;
}

.uh-metrics-bar {
  margin-top: 16px;
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 12px;
  background: #f8fafc;
  border: 1px solid #e2e8f0;
  border-radius: 4px;
  padding: 10px 14px;
}
.uh-metrics-bar strong {
  display: block;
  font-size: 12.5px;
  color: #1e293b;
}
.uh-metrics-bar span {
  display: block;
  font-size: 11px;
  color: #64748b;
  margin-top: 2px;
}

.um-btn {
  display: inline-flex;
  align-items: center;
  border: 1px solid #cfd9e3;
  background: #ffffff;
  color: #334155;
  font-size: 12px;
  font-weight: 600;
  padding: 6px 12px;
  border-radius: 3px;
  text-decoration: none;
  cursor: pointer;
  white-space: nowrap;
}
.um-btn:hover {
  background: #f1f5f9;
  color: #0f172a;
}
.um-btn.primary {
  background: #2f5568;
  border-color: #2f5568;
  color: #ffffff;
}
.um-btn.primary:hover {
  background: #234150;
}
.um-btn.sm {
  font-size: 11.2px;
  padding: 4px 10px;
}

.um-section {
  display: flex;
  flex-direction: column;
  gap: 14px;
}
.ums-head {
  display: flex;
  justify-content: space-between;
  align-items: flex-end;
  gap: 16px;
  flex-wrap: wrap;
  padding-bottom: 10px;
  border-bottom: 1.5px solid #dbe3ec;
}
.ums-no {
  font-family: 'Consolas', monospace;
  font-size: 10.5px;
  font-weight: 700;
  color: #64748b;
  letter-spacing: 0.4px;
}
.ums-head h2 {
  font-size: 16.5px;
  font-weight: 700;
  color: #0f172a;
  margin: 2px 0 0;
}

/* 01. 视频章节与播放器 */
.video-chapters {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}
.vc-chip {
  border: 1px solid #d5dfe9;
  background: #f8fafc;
  color: #334155;
  font-size: 11.2px;
  font-weight: 600;
  padding: 4px 9px;
  border-radius: 3px;
  cursor: pointer;
}
.vc-chip:hover {
  background: #e8eff6;
  border-color: #2f5568;
  color: #1e293b;
}
.video-stage {
  background: #0f172a;
  border: 1px solid #cbd5e1;
  border-radius: 4px;
  overflow: hidden;
}
.video-player {
  width: 100%;
  max-height: 610px;
  display: block;
}

/* 02. 全流程实板实验演示 */
.stage-filter,
.view-switch {
  display: inline-flex;
  background: #edf2f7;
  padding: 2px;
  border-radius: 3px;
  gap: 2px;
  flex-wrap: wrap;
}
.stage-filter button,
.view-switch button {
  border: none;
  background: transparent;
  color: #526071;
  font-size: 11.2px;
  font-weight: 600;
  padding: 3.5px 9px;
  border-radius: 2px;
  cursor: pointer;
}
.stage-filter button.active,
.view-switch button.active {
  background: #ffffff;
  color: #1e293b;
  font-weight: 700;
}

.exp-kpi-strip {
  display: grid;
  grid-template-columns: repeat(5, minmax(0, 1fr));
  gap: 10px;
  background: #f8fafc;
  border: 1px solid #dfe6ee;
  border-left: 3px solid #2f5568;
  border-radius: 3px;
  padding: 10px 14px;
}
.eks-cell span {
  display: block;
  font-size: 10.8px;
  color: #64748b;
}
.eks-cell strong {
  display: block;
  font-family: 'Consolas', 'Microsoft YaHei', monospace;
  font-size: 13.5px;
  color: #0f172a;
  margin: 2px 0;
}
.eks-cell.warn strong {
  color: #875d21;
}
.eks-cell.danger strong {
  color: #8c3727;
}
.eks-cell small {
  display: block;
  font-size: 10.5px;
  color: #526071;
}

.exp-timeline {
  display: flex;
  flex-direction: column;
  gap: 16px;
}
.exp-stage-card {
  display: grid;
  grid-template-columns: 1fr 470px;
  gap: 20px;
  padding: 16px;
  border: 1px solid #dfe7ef;
  border-radius: 4px;
  background: #ffffff;
  align-items: start;
}
.esc-head {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 10px;
}
.esc-badge {
  font-family: 'Consolas', monospace;
  font-size: 10.5px;
  font-weight: 700;
  background: #2f5568;
  color: #ffffff;
  padding: 2px 7px;
  border-radius: 2px;
  flex-shrink: 0;
}
.esc-head h3 {
  font-size: 14.5px;
  color: #0f172a;
  margin: 0;
}
.esc-block {
  margin-bottom: 9px;
}
.esc-block strong {
  display: block;
  font-size: 11.2px;
  color: #475569;
  margin-bottom: 2px;
}
.esc-block p {
  margin: 0;
  font-size: 12.4px;
  line-height: 1.58;
  color: #334155;
}
.esc-block.effect {
  background: #f8fafc;
  border-left: 2.5px solid #386b5e;
  padding: 7px 10px;
}
.esc-foot {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
  padding-top: 6px;
  border-top: 1px solid #f1f5f9;
}
.esc-metric {
  font-family: 'Consolas', monospace;
  font-size: 11px;
  color: #244354;
  background: #eef3f8;
  padding: 2px 7px;
  border-radius: 2px;
}
.esc-btns {
  display: flex;
  gap: 12px;
}
.um-link {
  border: none;
  background: none;
  color: #526071;
  font-size: 11.5px;
  font-weight: 600;
  cursor: pointer;
  text-decoration: none;
  padding: 0;
}
.um-link.strong {
  color: #2f5568;
}
.um-link:hover {
  text-decoration: underline;
}

.esc-shot,
.opc-shot {
  border: 1px solid #d5dfe9;
  border-radius: 3px;
  overflow: hidden;
  background: #f8fafc;
  cursor: zoom-in;
}
.esc-shot img,
.opc-shot img {
  width: 100%;
  height: auto;
  display: block;
}
.shot-bar {
  display: flex;
  justify-content: space-between;
  padding: 5px 9px;
  background: #f1f5f9;
  border-top: 1px solid #e2e8f0;
  font-size: 10.5px;
  color: #526071;
  font-family: 'Consolas', 'Microsoft YaHei', sans-serif;
}

.exp-table-wrap {
  margin-top: 4px;
}
.etw-title {
  display: flex;
  justify-content: space-between;
  align-items: baseline;
  flex-wrap: wrap;
  gap: 8px;
  margin-bottom: 6px;
  font-size: 12.2px;
}
.etw-title span {
  font-size: 11px;
  color: #64748b;
  font-family: 'Consolas', 'Microsoft YaHei', sans-serif;
}

/* 03. 五大分类 18 项功能操作卡片 */
.cat-tabs {
  display: flex;
  gap: 18px;
  flex-wrap: wrap;
  border-bottom: 1px solid #e5ebf1;
}
.cat-tabs button {
  background: none;
  border: none;
  border-bottom: 2px solid transparent;
  padding: 6px 2px 8px;
  font-size: 12.5px;
  font-weight: 600;
  color: #64748b;
  cursor: pointer;
}
.cat-tabs button em {
  font-style: normal;
  font-size: 11px;
  opacity: 0.8;
}
.cat-tabs button:hover {
  color: #1e293b;
}
.cat-tabs button.active {
  color: #0f172a;
  border-bottom-color: #2f5568;
  font-weight: 700;
}

.op-sub-pills {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}
.op-sub-pills button {
  border: 1px solid #d5dfe9;
  background: #ffffff;
  color: #475569;
  font-size: 11px;
  font-weight: 600;
  padding: 3px 8px;
  border-radius: 3px;
  cursor: pointer;
}
.op-sub-pills button.active {
  background: #2f5568;
  border-color: #2f5568;
  color: #ffffff;
}

.op-list {
  display: flex;
  flex-direction: column;
  gap: 16px;
}
.op-card {
  display: grid;
  grid-template-columns: 450px minmax(0, 1fr);
  gap: 22px;
  padding: 16px;
  border: 1px solid #dfe7ef;
  border-radius: 4px;
  background: #ffffff;
  align-items: start;
}
.opc-top {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  gap: 12px;
}
.opc-titles {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 7px;
}
.opc-code {
  font-family: 'Consolas', monospace;
  font-size: 10.8px;
  font-weight: 700;
  background: #edf2f7;
  color: #2f5568;
  padding: 2px 6px;
  border-radius: 2px;
}
.opc-cat {
  font-size: 11px;
  font-weight: 600;
  color: #64748b;
}
.opc-titles h3 {
  width: 100%;
  font-size: 14.5px;
  color: #0f172a;
  margin: 2px 0 0;
}
.opc-goal {
  font-size: 12.5px;
  color: #475569;
  margin: 7px 0 10px;
  line-height: 1.55;
}
.opc-steps {
  list-style: none;
  padding: 0;
  margin: 0 0 10px;
  display: flex;
  flex-direction: column;
  gap: 7px;
}
.opc-steps li {
  display: flex;
  align-items: flex-start;
  gap: 8px;
  font-size: 12.2px;
  line-height: 1.55;
  color: #334155;
}
.step-idx {
  width: 18px;
  height: 18px;
  border-radius: 2px;
  background: #e8eff6;
  color: #2f5568;
  font-family: 'Consolas', monospace;
  font-size: 10.8px;
  font-weight: 700;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
  margin-top: 2px;
}
.opc-tip {
  font-size: 11.5px;
  color: #526071;
  background: #f8fafc;
  border-left: 2.5px solid #94a3b8;
  padding: 5px 9px;
}

/* 学术三线表 */
.um-clean-table {
  width: 100%;
  border-collapse: collapse;
  font-size: 12.2px;
}
.um-clean-table th {
  text-align: left;
  padding: 8px 10px;
  font-size: 11.2px;
  font-weight: 600;
  color: #64748b;
  background: #fafbfc;
  border-top: 1.5px solid #cbd5e1;
  border-bottom: 1px solid #cbd5e1;
}
.um-clean-table td {
  padding: 8px 10px;
  border-bottom: 1px solid #eef2f7;
  color: #1e293b;
}
.um-clean-table tbody tr:last-child td {
  border-bottom: 1.5px solid #cbd5e1;
}
.um-clean-table th.num,
.um-clean-table td.num {
  text-align: right;
  font-family: 'Consolas', monospace;
}
.um-clean-table td.accent {
  color: #8c3727;
  font-weight: 700;
}
.mono-td {
  font-family: 'Consolas', 'Microsoft YaHei', monospace;
  font-size: 11.5px;
  color: #244354;
}

.um-fold {
  border: 1px solid #dfe7ef;
  border-radius: 3px;
  padding: 8px 12px;
  background: #fafbfc;
}
.um-fold summary {
  font-size: 12.5px;
  font-weight: 600;
  color: #2f5568;
  cursor: pointer;
}
.um-fold-body {
  margin-top: 8px;
  font-size: 12.2px;
  color: #334155;
}
.um-code {
  margin: 8px 0 0;
  padding: 10px 12px;
  background: #0f172a;
  color: #e2e8f0;
  border-radius: 3px;
  font-family: 'Consolas', monospace;
  font-size: 11.5px;
  overflow-x: auto;
}

/* 灯箱 */
.um-lightbox {
  position: fixed;
  inset: 0;
  background: rgba(15, 23, 42, 0.82);
  z-index: 9999;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 24px;
}
.ulb-dialog {
  max-width: 1380px;
  width: 100%;
  background: #ffffff;
  border-radius: 4px;
  overflow: hidden;
  display: flex;
  flex-direction: column;
  max-height: 94vh;
}
.ulb-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  padding: 10px 16px;
  background: #f8fafc;
  border-bottom: 1px solid #e2e8f0;
  gap: 12px;
}
.ulb-head code {
  font-family: 'Consolas', monospace;
  font-size: 11.5px;
  background: #2f5568;
  color: #ffffff;
  padding: 2px 7px;
  border-radius: 2px;
  margin-right: 8px;
}
.ulb-controls {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 12px;
}
.ulb-controls button {
  border: 1px solid #cbd5e1;
  background: #ffffff;
  padding: 3px 9px;
  border-radius: 3px;
  font-size: 11.5px;
  cursor: pointer;
}
.ulb-controls button.close {
  background: #1e293b;
  border-color: #1e293b;
  color: #ffffff;
}
.ulb-img-wrap {
  overflow: auto;
  background: #0f172a;
  display: flex;
  justify-content: center;
}
.ulb-img-wrap img {
  max-width: 100%;
  max-height: 80vh;
  object-fit: contain;
}
.ulb-foot {
  padding: 8px 16px;
  font-size: 12px;
  color: #475569;
  background: #f8fafc;
  border-top: 1px solid #e2e8f0;
}

@media (max-width: 1120px) {
  .um-shell {
    grid-template-columns: 1fr;
  }
  .um-toc {
    display: none;
  }
  .op-card,
  .exp-stage-card,
  .uh-metrics-bar,
  .exp-kpi-strip {
    grid-template-columns: 1fr;
  }
}
</style>
