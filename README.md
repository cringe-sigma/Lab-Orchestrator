# Lab-Orchestrator (`0.1.0`)

面向嵌入式实时性与计算机体系结构研究团队的多核共享存储争用实验编排平台。支持通过 SSH 自动纳管多块嵌入式开发板（如树莓派 4B Cortex-A72 等）、跨天时段预约、七步非强制实验决策引导、全核对称「真实程序 / 合成原语」部署、C11 `@param` 标签与实板 GCC 多级优化 ARM64 汇编 2D CFG 对比、交互式片上存储拓扑与五级 PMU 资源使用度分析、三相屏障配对实测、`M×N` 批量矩阵扫描、覆盖引导异构争用套件自动调参、多板 SLAM/车载座舱流水线编排，以及十类科研矢量图表与 LaTeX 三线表一键导出。

## 用户手册与 1080p 全流程演示视频

* **分类图文用户手册（5 大功能分类 · 18 项逐点操作指南 · 树莓派 4B 七阶段实测闭环）**：[docs/USER_MANUAL.md](docs/USER_MANUAL.md)
* **Web 交互式手册（含内嵌 1080p 视频 10 章节秒跳、分类过滤与原图灯箱）**：启动服务后访问 `/manual`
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
