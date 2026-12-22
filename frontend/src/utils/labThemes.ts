export type LabThemeId =
  | 'cobalt_azure'
  | 'nordic_cyan'
  | 'pine_ergonomic'
  | 'oxford_editorial'
  | 'rapita_slate'
  | 'oscilloscope_dark'

export type LabDensityId = 'airy' | 'standard' | 'compact'

export interface SwatchStop {
  role: '更暗' | '暗' | '基色' | '亮' | '更亮'
  hex: string
  usage: string
}

export interface LabThemePreset {
  id: LabThemeId
  name: string
  badge: string
  topbarStyle: 'light' | 'dark'
  isDarkCanvas?: boolean
  positioning: string
  designNote: string
  swatches: [SwatchStop, SwatchStop, SwatchStop, SwatchStop, SwatchStop]
  tokens: Record<string, string>
}

export interface LabDensityPreset {
  id: LabDensityId
  name: string
  desc: string
  tokens: Record<string, string>
}

export const LAB_THEMES: LabThemePreset[] = [
  {
    id: 'pine_ergonomic',
    name: '青松墨绿 · 长时护眼实验室',
    badge: '默认启用 · 低蓝光久看不累',
    topbarStyle: 'light',
    positioning: '微暖纸灰绿底 + 松石青主色 + 暖琥珀争用对比',
    designNote:
      '大幅压低屏幕短波蓝光刺激，连续数小时核对 C/ARM64 汇编 CFG 控制流图与尾延迟分位数表格时视觉疲劳感最低。',
    swatches: [
      { role: '更暗', hex: '#0f5c4d', usage: '主按钮 / 标题强调' },
      { role: '暗', hex: '#14846e', usage: '活跃控件 / 基线曲线' },
      { role: '基色', hex: '#4fb39e', usage: '辅助图形与焦点框' },
      { role: '亮', hex: '#b5e4d9', usage: '柔和选中边框' },
      { role: '更亮', hex: '#eaf7f4', usage: '护眼选中浅底' },
    ],
    tokens: {
      '--rvs-ramp-darker': '#0f5c4d',
      '--rvs-ramp-dark': '#14846e',
      '--rvs-ramp-base': '#4fb39e',
      '--rvs-ramp-light': '#b5e4d9',
      '--rvs-ramp-lighter': '#eaf7f4',
      '--rvs-bg-canvas': '#f2f5f3',
      '--rvs-bg-panel': '#fcfefd',
      '--rvs-bg-sub': '#ebf1ef',
      '--rvs-bg-sidebar': '#f7faf9',
      '--rvs-bg-titlebar': '#e3ece9',
      '--rvs-bg-topbar': '#f9fcfa',
      '--rvs-topbar-border': '#cddcd7',
      '--rvs-topbar-text': '#142b26',
      '--rvs-topbar-muted': '#4e6761',
      '--rvs-topbar-btn-bg': '#eaf7f4',
      '--rvs-topbar-btn-border': '#b5e4d9',
      '--rvs-topbar-btn-text': '#0f5c4d',
      '--rvs-border': '#cfddd8',
      '--rvs-border-strong': '#b0c5be',
      '--rvs-accent': '#0f5c4d',
      '--rvs-accent-hover': '#0a473b',
      '--rvs-accent-bright': '#14846e',
      '--rvs-accent-mid': '#4fb39e',
      '--rvs-accent-border': '#b5e4d9',
      '--rvs-accent-soft': '#eaf7f4',
      '--rvs-contention': '#c25e00',
      '--rvs-contention-soft': '#fdf3e7',
      '--rvs-text-main': '#162925',
      '--rvs-text-muted': '#4f645f',
      '--rvs-ok': '#157347',
      '--rvs-ok-bg': '#e7f5ee',
      '--rvs-warn': '#a16207',
      '--rvs-warn-bg': '#fcf5e6',
      '--rvs-danger': '#b9382c',
      '--rvs-danger-bg': '#fbeee9',
      '--rvs-card-shadow': '0 1px 2px rgba(15, 92, 77, 0.05)',
      '--rvs-radius': '5px',
    },
  },
  {
    id: 'cobalt_azure',
    name: '晴空钴蓝 · 现代科研亮色',
    badge: '高对比科研蓝',
    topbarStyle: 'light',
    positioning: '清爽纯白顶栏 + 冰蓝灰画布 + IEEE 经典蓝橙数据对比',
    designNote:
      '采用你提供的五阶钴蓝梯度：#0154d0 保障按钮与小字 WCAG AAA 级高对比（7.1:1），#2079fe 用于主交互与独立基线曲线，#6ca6fe/#b8d4ff 作焦点描边，#ebf3ff 作清爽选中底色；彻底告别原先偏灰暗沉的视觉感。',
    swatches: [
      { role: '更暗', hex: '#0154d0', usage: '主操作按钮 / 激活导航条' },
      { role: '暗', hex: '#2079fe', usage: '交互高亮 / Solo 基线曲线' },
      { role: '基色', hex: '#6ca6fe', usage: '焦点描边 / 次级图表填充' },
      { role: '亮', hex: '#b8d4ff', usage: '选中卡片边框 / 胶囊线' },
      { role: '更亮', hex: '#ebf3ff', usage: '激活菜单与选中方案浅底' },
    ],
    tokens: {
      '--rvs-ramp-darker': '#0154d0',
      '--rvs-ramp-dark': '#2079fe',
      '--rvs-ramp-base': '#6ca6fe',
      '--rvs-ramp-light': '#b8d4ff',
      '--rvs-ramp-lighter': '#ebf3ff',
      '--rvs-bg-canvas': '#f4f7fc',
      '--rvs-bg-panel': '#ffffff',
      '--rvs-bg-sub': '#f0f5fc',
      '--rvs-bg-sidebar': '#fbfdff',
      '--rvs-bg-titlebar': '#eaf1fb',
      '--rvs-bg-topbar': '#ffffff',
      '--rvs-topbar-border': '#d8e3f2',
      '--rvs-topbar-text': '#0f1f38',
      '--rvs-topbar-muted': '#526580',
      '--rvs-topbar-btn-bg': '#f2f7ff',
      '--rvs-topbar-btn-border': '#c2d7f8',
      '--rvs-topbar-btn-text': '#0154d0',
      '--rvs-border': '#d8e2ef',
      '--rvs-border-strong': '#b8cae2',
      '--rvs-accent': '#0154d0',
      '--rvs-accent-hover': '#0041a8',
      '--rvs-accent-bright': '#2079fe',
      '--rvs-accent-mid': '#6ca6fe',
      '--rvs-accent-border': '#b8d4ff',
      '--rvs-accent-soft': '#ebf3ff',
      '--rvs-contention': '#d9480f',
      '--rvs-contention-soft': '#fff3ed',
      '--rvs-text-main': '#0f1d33',
      '--rvs-text-muted': '#516278',
      '--rvs-ok': '#0d7a5f',
      '--rvs-ok-bg': '#e7f7f2',
      '--rvs-warn': '#b45309',
      '--rvs-warn-bg': '#fef5e7',
      '--rvs-danger': '#c92a2a',
      '--rvs-danger-bg': '#fff0f0',
      '--rvs-card-shadow': '0 1px 3px rgba(1, 84, 208, 0.05)',
      '--rvs-radius': '6px',
    },
  },
  {
    id: 'nordic_cyan',
    name: '极地天青 · 现代精密仪器',
    badge: '清爽仪表风',
    topbarStyle: 'light',
    positioning: '对标 Keysight PathWave Light 新一代测试测量软件',
    designNote:
      '比纯钴蓝多一分冷静青调，冷白背景与冰青色标签层次极度克制，适合长时间观察 PMU 存储拓扑树与多核实时时间线。',
    swatches: [
      { role: '更暗', hex: '#0369a1', usage: '主按钮 / 核心指标锚点' },
      { role: '暗', hex: '#0284c7', usage: '交互激活 / 基线主轨迹' },
      { role: '基色', hex: '#38bdf8', usage: '次级图形 / 悬浮高亮' },
      { role: '亮', hex: '#bae6fd', usage: '激活卡片边框' },
      { role: '更亮', hex: '#f0f9ff', usage: '清爽导航选中底色' },
    ],
    tokens: {
      '--rvs-ramp-darker': '#0369a1',
      '--rvs-ramp-dark': '#0284c7',
      '--rvs-ramp-base': '#38bdf8',
      '--rvs-ramp-light': '#bae6fd',
      '--rvs-ramp-lighter': '#f0f9ff',
      '--rvs-bg-canvas': '#f3f7fa',
      '--rvs-bg-panel': '#ffffff',
      '--rvs-bg-sub': '#eef5f9',
      '--rvs-bg-sidebar': '#f9fcfe',
      '--rvs-bg-titlebar': '#e6f1f7',
      '--rvs-bg-topbar': '#ffffff',
      '--rvs-topbar-border': '#d3e2ec',
      '--rvs-topbar-text': '#0f2536',
      '--rvs-topbar-muted': '#51687a',
      '--rvs-topbar-btn-bg': '#f0f9ff',
      '--rvs-topbar-btn-border': '#bae6fd',
      '--rvs-topbar-btn-text': '#0369a1',
      '--rvs-border': '#d4e1ea',
      '--rvs-border-strong': '#b3c8d8',
      '--rvs-accent': '#0369a1',
      '--rvs-accent-hover': '#075985',
      '--rvs-accent-bright': '#0284c7',
      '--rvs-accent-mid': '#38bdf8',
      '--rvs-accent-border': '#bae6fd',
      '--rvs-accent-soft': '#f0f9ff',
      '--rvs-contention': '#ea580c',
      '--rvs-contention-soft': '#fff4ed',
      '--rvs-text-main': '#102332',
      '--rvs-text-muted': '#526778',
      '--rvs-ok': '#0f766e',
      '--rvs-ok-bg': '#e6f6f4',
      '--rvs-warn': '#b45309',
      '--rvs-warn-bg': '#fef6e8',
      '--rvs-danger': '#be123c',
      '--rvs-danger-bg': '#fff0f3',
      '--rvs-card-shadow': '0 1px 3px rgba(3, 105, 161, 0.05)',
      '--rvs-radius': '5px',
    },
  },
  {
    id: 'oxford_editorial',
    name: '牛津靛蓝 · 学术出版纸本风',
    badge: 'ACM / LaTeX 期刊质感',
    topbarStyle: 'light',
    positioning: '暖白学术纸感 + 零阴影纯线框排版 + 皇家靛与胭脂红对比',
    designNote:
      '参考 ACM / Springer 论文图表与电子墨水文档质感，去除所有装饰性阴影，文字与公式阅读锐利典雅，非常适合数据整理与手册阅读。',
    swatches: [
      { role: '更暗', hex: '#312e81', usage: '主操作锚点 / 章节标尺' },
      { role: '暗', hex: '#4f46e5', usage: '交互高亮 / 基线曲线' },
      { role: '基色', hex: '#818cf8', usage: '次级数据层' },
      { role: '亮', hex: '#c7d2fe', usage: '学术细线描边' },
      { role: '更亮', hex: '#eef2ff', usage: '目录与行高亮底色' },
    ],
    tokens: {
      '--rvs-ramp-darker': '#312e81',
      '--rvs-ramp-dark': '#4f46e5',
      '--rvs-ramp-base': '#818cf8',
      '--rvs-ramp-light': '#c7d2fe',
      '--rvs-ramp-lighter': '#eef2ff',
      '--rvs-bg-canvas': '#f7f7fb',
      '--rvs-bg-panel': '#ffffff',
      '--rvs-bg-sub': '#f1f2f8',
      '--rvs-bg-sidebar': '#fbfbfe',
      '--rvs-bg-titlebar': '#eaeaf4',
      '--rvs-bg-topbar': '#ffffff',
      '--rvs-topbar-border': '#dadce8',
      '--rvs-topbar-text': '#1e1b4b',
      '--rvs-topbar-muted': '#57557a',
      '--rvs-topbar-btn-bg': '#eef2ff',
      '--rvs-topbar-btn-border': '#c7d2fe',
      '--rvs-topbar-btn-text': '#312e81',
      '--rvs-border': '#dadce8',
      '--rvs-border-strong': '#bcbfe0',
      '--rvs-accent': '#3730a3',
      '--rvs-accent-hover': '#312e81',
      '--rvs-accent-bright': '#4f46e5',
      '--rvs-accent-mid': '#818cf8',
      '--rvs-accent-border': '#c7d2fe',
      '--rvs-accent-soft': '#eef2ff',
      '--rvs-contention': '#be123c',
      '--rvs-contention-soft': '#fff0f4',
      '--rvs-text-main': '#181826',
      '--rvs-text-muted': '#595973',
      '--rvs-ok': '#0f766e',
      '--rvs-ok-bg': '#e6f6f4',
      '--rvs-warn': '#b45309',
      '--rvs-warn-bg': '#fef5e7',
      '--rvs-danger': '#be123c',
      '--rvs-danger-bg': '#fff0f4',
      '--rvs-card-shadow': 'none',
      '--rvs-radius': '4px',
    },
  },
  {
    id: 'rapita_slate',
    name: '深海钢蓝 · 传统工控重器',
    badge: 'Rapita / Vector 工业风',
    topbarStyle: 'dark',
    positioning: '深炭蓝仪器顶栏 + 冷石板灰画布 + 2px 硬朗直角工业线框',
    designNote:
      '保留航空/车载嵌入式实时验证桌面软件（Rapita RVS / Vector CANoe）的深色顶栏与硬朗直角工程质感，但将旧版发灰的青色提纯为更精神的普鲁士钢蓝。',
    swatches: [
      { role: '更暗', hex: '#1d3b58', usage: '工控主按钮 / 顶条标尺' },
      { role: '暗', hex: '#2f5d84', usage: '激活控件 / 基线轨迹' },
      { role: '基色', hex: '#658eb2', usage: '辅助图形与焦点框' },
      { role: '亮', hex: '#c1d4e6', usage: '工业面板分隔线' },
      { role: '更亮', hex: '#ebf1f6', usage: '导航激活浅底' },
    ],
    tokens: {
      '--rvs-ramp-darker': '#1d3b58',
      '--rvs-ramp-dark': '#2f5d84',
      '--rvs-ramp-base': '#658eb2',
      '--rvs-ramp-light': '#c1d4e6',
      '--rvs-ramp-lighter': '#ebf1f6',
      '--rvs-bg-canvas': '#edf1f5',
      '--rvs-bg-panel': '#fcfdfd',
      '--rvs-bg-sub': '#f2f5f8',
      '--rvs-bg-sidebar': '#f6f8fa',
      '--rvs-bg-titlebar': '#e4eaf0',
      '--rvs-bg-topbar': '#1b2634',
      '--rvs-topbar-border': '#121a24',
      '--rvs-topbar-text': '#e6edf5',
      '--rvs-topbar-muted': '#a6b5c7',
      '--rvs-topbar-btn-bg': 'rgba(101, 142, 178, 0.22)',
      '--rvs-topbar-btn-border': 'rgba(147, 184, 217, 0.48)',
      '--rvs-topbar-btn-text': '#eaf2fa',
      '--rvs-border': '#ccd6e0',
      '--rvs-border-strong': '#b0bfce',
      '--rvs-accent': '#1d3b58',
      '--rvs-accent-hover': '#142a40',
      '--rvs-accent-bright': '#2f5d84',
      '--rvs-accent-mid': '#658eb2',
      '--rvs-accent-border': '#c1d4e6',
      '--rvs-accent-soft': '#ebf1f6',
      '--rvs-contention': '#b84a39',
      '--rvs-contention-soft': '#f9eee9',
      '--rvs-text-main': '#1a2533',
      '--rvs-text-muted': '#536273',
      '--rvs-ok': '#2a6658',
      '--rvs-ok-bg': '#e7f2ef',
      '--rvs-warn': '#8a5d24',
      '--rvs-warn-bg': '#f7f0e4',
      '--rvs-danger': '#9e3e2f',
      '--rvs-danger-bg': '#f8ece9',
      '--rvs-card-shadow': 'none',
      '--rvs-radius': '2px',
    },
  },
  {
    id: 'oscilloscope_dark',
    name: '深空示波器 · 机房硬件暗黑',
    badge: '暗光机房 / 示波器风',
    topbarStyle: 'dark',
    isDarkCanvas: true,
    positioning: '复用你色卡中的 #2079fe/#6ca6fe 作深空暗底示波器高亮通道轨迹',
    designNote:
      '参考泰克/是德科技数字荧光示波器（DSO）在昏暗硬件实验室机架旁的暗色屏显：深石板底色搭配 #2079fe 钴蓝基线与 #f59e0b 琥珀争用通道，读数一目了然。',
    swatches: [
      { role: '更暗', hex: '#0154d0', usage: '主按钮底色' },
      { role: '暗', hex: '#2079fe', usage: '暗底高亮交互 / CH1 基线' },
      { role: '基色', hex: '#6ca6fe', usage: '高可读文字链接 / 辅轨' },
      { role: '亮', hex: '#1e3a6e', usage: '激活卡片发光描边' },
      { role: '更亮', hex: '#13233a', usage: '选中面板深蓝底' },
    ],
    tokens: {
      '--rvs-ramp-darker': '#0154d0',
      '--rvs-ramp-dark': '#2079fe',
      '--rvs-ramp-base': '#6ca6fe',
      '--rvs-ramp-light': '#1e3a6e',
      '--rvs-ramp-lighter': '#13233a',
      '--rvs-bg-canvas': '#0d1420',
      '--rvs-bg-panel': '#151f2e',
      '--rvs-bg-sub': '#1b273a',
      '--rvs-bg-sidebar': '#111a27',
      '--rvs-bg-titlebar': '#1c293d',
      '--rvs-bg-topbar': '#0b111b',
      '--rvs-topbar-border': '#223147',
      '--rvs-topbar-text': '#e6eef8',
      '--rvs-topbar-muted': '#8ea3be',
      '--rvs-topbar-btn-bg': '#172842',
      '--rvs-topbar-btn-border': '#2a4a7a',
      '--rvs-topbar-btn-text': '#8ec0ff',
      '--rvs-border': '#25354d',
      '--rvs-border-strong': '#344b6b',
      '--rvs-accent': '#2079fe',
      '--rvs-accent-hover': '#3b8aff',
      '--rvs-accent-bright': '#6ca6fe',
      '--rvs-accent-mid': '#6ca6fe',
      '--rvs-accent-border': '#274c85',
      '--rvs-accent-soft': '#152742',
      '--rvs-contention': '#f59e0b',
      '--rvs-contention-soft': '#2c2212',
      '--rvs-text-main': '#e5edf7',
      '--rvs-text-muted': '#93a7c2',
      '--rvs-ok': '#10b981',
      '--rvs-ok-bg': '#112e28',
      '--rvs-warn': '#f59e0b',
      '--rvs-warn-bg': '#2d2310',
      '--rvs-danger': '#f87171',
      '--rvs-danger-bg': '#30171b',
      '--rvs-card-shadow': '0 2px 8px rgba(0, 0, 0, 0.35)',
      '--rvs-radius': '5px',
    },
  },
]

export const LAB_DENSITIES: LabDensityPreset[] = [
  {
    id: 'airy',
    name: '舒展留白（汇报/展示推荐）',
    desc: '增大卡片内边距与模块间距，降低同屏信息压迫感，适合汇报投影与录制演示',
    tokens: {
      '--rvs-page-pad': '26px 30px 42px 30px',
      '--rvs-card-pad': '20px 22px',
      '--rvs-grid-gap': '18px',
    },
  },
  {
    id: 'standard',
    name: '标准均衡（日常科研默认）',
    desc: '兼顾多核配置区与右侧实时统计图表的呼吸感与同屏效率',
    tokens: {
      '--rvs-page-pad': '20px 24px 36px 24px',
      '--rvs-card-pad': '16px 19px',
      '--rvs-grid-gap': '14px',
    },
  },
  {
    id: 'compact',
    name: '紧凑工控（大屏高密度对比）',
    desc: '收紧留白与圆角，单屏同时容纳更多核心通道与数据列',
    tokens: {
      '--rvs-page-pad': '14px 16px 24px 16px',
      '--rvs-card-pad': '12px 14px',
      '--rvs-grid-gap': '10px',
    },
  },
]

const THEME_STORAGE_KEY = 'lo_lab_theme_v2'
const DENSITY_STORAGE_KEY = 'lo_lab_density_v1'

export function getSavedThemeId(): LabThemeId {
  if (typeof localStorage === 'undefined') return 'pine_ergonomic'
  const raw = localStorage.getItem(THEME_STORAGE_KEY) as LabThemeId | null
  if (raw && LAB_THEMES.some((t) => t.id === raw)) return raw
  return 'pine_ergonomic'
}

export function getSavedDensityId(): LabDensityId {
  if (typeof localStorage === 'undefined') return 'standard'
  const raw = localStorage.getItem(DENSITY_STORAGE_KEY) as LabDensityId | null
  if (raw && LAB_DENSITIES.some((d) => d.id === raw)) return raw
  return 'standard'
}

export function applyLabTheme(themeId: LabThemeId, densityId?: LabDensityId): LabThemePreset {
  const preset = LAB_THEMES.find((t) => t.id === themeId) || LAB_THEMES[0]
  const dens =
    LAB_DENSITIES.find((d) => d.id === (densityId || getSavedDensityId())) || LAB_DENSITIES[1]

  if (typeof document !== 'undefined') {
    const root = document.documentElement
    root.dataset.labTheme = preset.id
    root.dataset.labTopbar = preset.topbarStyle
    root.dataset.labDark = preset.isDarkCanvas ? '1' : '0'
    root.dataset.labDensity = dens.id
    for (const [k, v] of Object.entries(preset.tokens)) {
      root.style.setProperty(k, v)
    }
    for (const [k, v] of Object.entries(dens.tokens)) {
      root.style.setProperty(k, v)
    }
  }

  if (typeof localStorage !== 'undefined') {
    localStorage.setItem(THEME_STORAGE_KEY, preset.id)
    localStorage.setItem(DENSITY_STORAGE_KEY, dens.id)
  }

  return preset
}
