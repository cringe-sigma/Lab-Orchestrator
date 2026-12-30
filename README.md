# Lab-Orchestrator (`0.3.0`)

面向嵌入式实时性与计算机体系结构研究团队的多核共享存储争用实验编排平台。支持全通道自动搜索与纳管嵌入式开发板（`~/.ssh/config`、直连局域网/mDNS SSH 与 USB 串口开发板，内置 Web 一键免密配网、串口唤醒 `sshd` 与无 `gcc` 板卡自动交叉编译/代理安装）、远程电源通断与实体开关脉冲连接器（5 类硬件驱动与上电自探测）、抗代理波动的内置公网 HTTPS 隧道守护、跨天 `±1h` 时段预约、免强制方案的中心化多核干扰实验台（全核对称支持「真实 C 程序 / 合成干扰原语」与 `<64B` 子缓存行至跨行步长）、与 CPU 核心解耦的静态程序库（支持「实板测量最坏干扰动态回填 + 自定义范围生成 + 自定义离散取值/快照」的 C11 `@param` 与合成干扰原语参数预览、循环嵌套 CFG、纯静态 GCC 多级优化 ARM64 汇编 2D CFG）、由实板 `sysfs/getconf` 探测与芯片手册自动补全的对称硬件共享存储拓扑、100% 全样本保留的三相屏障配对实测（无偏剥离同步开销 `O_sync`）、严格区分软件 `干扰原语` 与 `Linux perf` 硬件 PMU 证据的 Rapita RVS 风格科研图表工作台（涵盖热力图、热点图、折线图、簇状双层柱图、箱线图、小提琴/云雨图、饼/环形图、`pWCET` 对数超越概率图、哑铃时限裕度图等 19 类可视化，支持数据域自适应聚焦、框选放大、自定义数据选入/手工录入及单组多轮次与全分位自动展开）、支持逐节点切换「固定真实应用组 ↔ 最坏干扰搜索结果」与基于单核基线校准端到端 `总时限` 的 `多板协同测试`、面向航空电子 `AC 20-193 / DO-178C / DO-254` 的多核干扰归因与适航辅助符合性报告，以及最低权限只读 AI 分析子用户（`ai_analyst`，全局快捷键 `Alt+A / Alt+H`）与指向即查术语词典（`Q / Alt+D`）。

## 用户手册与 1080p 全流程演示视频

* **详尽控件级图文用户手册（6 大功能域 · 30 个模块 · 树莓派 4B 十二阶段全流程实验）**：[docs/USER_MANUAL.md](docs/USER_MANUAL.md)
* **Web 交互式手册（含内嵌 1080p 视频 16 章节秒跳、控件检索过滤与 42 张原图灯箱）**：启动服务后访问 `/manual`
* **1080p 中文字幕全流程演示视频**：[frontend/public/demo/lab_orchestrator_demo.mp4](frontend/public/demo/lab_orchestrator_demo.mp4)（配套字幕 [lab_orchestrator_demo.srt](frontend/public/demo/lab_orchestrator_demo.srt)）

## 快速启动

### 方式一：单端口双栈生产服务器（同时托管 Web UI + API + WebSocket + 公网 HTTPS 隧道）

```powershell
# Windows 一键启动（默认监听 8088 端口，同时支持 IPv4 / 公网 IPv6 / Cloudflare HTTPS 隧道）
.\start-public-server.bat

# 或手动运行：
cd frontend && npm install && npm run build
cd ../backend && python run_server.py --port 8088
```

### 方式二：前后端分离开发模式

```bash
# 1. 启动后端 (Port 8088)
cd backend
pip install -r requirements.txt
python run_server.py --port 8088

# 2. 启动前端热更新开发服 (Port 5173)
cd frontend
npm install
npm run dev -- --host 0.0.0.0 --port 5173
```

### 方式三：Linux / POSIX 命令行接口 (`lab-ctl`)

```bash
python cli/lab_cli.py --server http://127.0.0.1:8088 boards
python cli/lab_cli.py --offline gen-c --preset rpi4_hetero_triad
```

## 目录结构

```text
backend/       — FastAPI 异步后端（SSH 板卡自动发现、三相屏障 C11 争用引擎、GCC 汇编提取、自动调参、多板编排、SQLite 持久化）
frontend/      — Vue 3 + TypeScript 实验工作台（逐核争用实测、交互式 SoC 存储拓扑与 PMU、科研图表总库、交互式用户手册）
cli/           — lab-ctl 命令行工具（支持远程服务调用与离线零依赖 C11 / ARM64 汇编生成）
docs/          — 架构说明与分类图文用户手册 (docs/USER_MANUAL.md)
scripts/       — 双栈公网服务启动与辅助脚本
```
