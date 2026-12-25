# Lab-Orchestrator 7x24 本地进程级秒级自愈守护脚本 (Windows PowerShell)
# 用途：即使关闭编辑器/终端窗口，也能每 15 秒探测 127.0.0.1:8088/api/health，异常退出时自动拉起服务并记录日志。
# 注册开机/登录后台自启方法（PowerShell 执行一次即可）：
#   $action = New-ScheduledTaskAction -Execute "powershell.exe" -Argument "-NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$PSScriptRoot\keepalive_watchdog.ps1`""
#   $trigger = New-ScheduledTaskTrigger -AtLogOn
#   Register-ScheduledTask -TaskName "Lab-Orchestrator-Watchdog" -Action $action -Trigger $trigger -Force

$ErrorActionPreference = "SilentlyContinue"
$RepoRoot = Split-Path -Parent $PSScriptRoot
$BackendDir = Join-Path $RepoRoot "backend"
$PythonExe = Join-Path $BackendDir ".venv\Scripts\python.exe"
$ServerScript = Join-Path $BackendDir "run_server.py"
$DataDir = Join-Path $BackendDir "data"
if (-not (Test-Path $DataDir)) { New-Item -ItemType Directory -Path $DataDir | Out-Null }
$WatchdogLog = Join-Path $DataDir "watchdog.log"
$ServerOutLog = Join-Path $DataDir "server_stdout.log"
$ServerErrLog = Join-Path $DataDir "server_stderr.log"

function Write-WatchdogLog([string]$msg) {
    $ts = (Get-Date).ToString("yyyy-MM-dd HH:mm:ss")
    Add-Content -Path $WatchdogLog -Value "[$ts] $msg" -Encoding UTF8
}

Write-WatchdogLog "Watchdog started (monitoring http://127.0.0.1:8088/api/health every 15s)"

while ($true) {
    $healthy = $false
    try {
        $resp = curl.exe -sS -m 4 --noproxy "*" "http://127.0.0.1:8088/api/health" 2>$null
        if ($resp -match '"status"\s*:\s*"ok"') {
            $healthy = $true
        }
    } catch {
        $healthy = $false
    }

    if (-not $healthy) {
        Write-WatchdogLog "Health probe failed on port 8088. Checking/restarting run_server.py..."
        Start-Process -FilePath $PythonExe `
            -ArgumentList "-u `"$ServerScript`" --port 8088" `
            -WorkingDirectory $BackendDir `
            -WindowStyle Hidden `
            -RedirectStandardOutput $ServerOutLog `
            -RedirectStandardError $ServerErrLog
        Start-Sleep -Seconds 8
    }

    Start-Sleep -Seconds 15
}
