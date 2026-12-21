# Lab-Orchestrator 本机单端口双栈 (IPv4 + 公网 IPv6) 公网服务器一键启动脚本
# 用法：右键 start-public-server.bat 选择“以管理员身份运行”（首次自动放行防火墙并关闭接通电源休眠）

$ErrorActionPreference = "Stop"
$RootDir = Split-Path -Parent $PSScriptRoot
$FrontendDir = Join-Path $RootDir "frontend"
$BackendDir = Join-Path $RootDir "backend"
$Port = 8088

if (Test-Path "C:\Users\11\scoop\shims") {
    $env:PATH = "C:\Users\11\scoop\shims;" + $env:PATH
}
if (Test-Path "C:\Users\11\scoop\apps\nodejs-lts\current") {
    $env:PATH = "C:\Users\11\scoop\apps\nodejs-lts\current;" + $env:PATH
}

Write-Host "=====================================================================" -ForegroundColor Cyan
Write-Host "  Lab-Orchestrator 本机公网/跨平台单端口服务器启动器 (Port $Port)" -ForegroundColor Cyan
Write-Host "=====================================================================" -ForegroundColor Cyan

# 1. 检查前端生产静态包 frontend/dist 是否存在，不存在则自动构建
$DistIndex = Join-Path $FrontendDir "dist\index.html"
if (-not (Test-Path $DistIndex)) {
    Write-Host "[1/3] 正在构建前端生产静态包 (frontend/dist)..." -ForegroundColor Yellow
    Push-Location $FrontendDir
    npm run build
    Pop-Location
} else {
    Write-Host "[1/3] 已检测到前端静态包 frontend/dist (如需更新界面可执行 npm run build)" -ForegroundColor Green
}

# 2. 若当前具有管理员权限，自动添加 Windows 防火墙放行规则并禁止接通电源时自动睡眠
$IsAdmin = ([Security.Principal.WindowsPrincipal] [Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole(
    [Security.Principal.WindowsBuiltInRole]::Administrator
)
if ($IsAdmin) {
    $RuleName = "Lab-Orchestrator-Public-8088"
    $Existing = Get-NetFirewallRule -DisplayName $RuleName -ErrorAction SilentlyContinue
    if (-not $Existing) {
        New-NetFirewallRule -DisplayName $RuleName -Direction Inbound -Protocol TCP -LocalPort $Port,5173 -Action Allow | Out-Null
        Write-Host "[2/3] 已自动在 Windows 防火墙放行入站端口 TCP $Port / 5173" -ForegroundColor Green
    } else {
        Write-Host "[2/3] Windows 防火墙入站规则已就绪 ($RuleName)" -ForegroundColor Green
    }
    powercfg /change standby-timeout-ac 0 | Out-Null
    Write-Host "      已设置接通电源时不自动睡眠（锁屏/关显示器不影响校外访问）" -ForegroundColor Green
} else {
    powercfg /change standby-timeout-ac 0 | Out-Null
    Write-Host "[2/3] 已关闭接通电源自动休眠，并将自动启动内置公网 HTTPS 反向隧道（免防火墙放行即可校外访问）。" -ForegroundColor Green
}

# 3. 启动双栈 (IPv4 0.0.0.0 + 公网 IPv6 [::]) 单端口服务器
Write-Host "[3/3] 正在启动双栈单端口服务器 (同时托管网页 UI + API + WebSocket)..." -ForegroundColor Cyan
Push-Location $BackendDir
.\.venv\Scripts\python.exe run_server.py --port $Port
Pop-Location
