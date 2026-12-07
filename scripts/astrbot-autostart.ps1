<#
.SYNOPSIS
    让 AstrBot 随 Windows 登录自动启动（机器人 7x24 在线的第一步）。

.DESCRIPTION
    AstrBot 是「电脑上的一个进程」：关掉它、注销、关机，机器人就离线，群里任何插件都不会响应。
    这个脚本给当前用户建一个「登录时自动启动 AstrBot」的计划任务，开机登录后无人值守拉起。

    注意：真正 7x24 需要一台不关机的机器（旧笔记本 / 迷你主机 / 云服务器）。
    本脚本只解决「开机后不用手动点图标」这一半问题。

.PARAMETER Exe
    AstrBot 可执行文件路径。省略时自动在常见位置探测（桌面版）。

.PARAMETER TaskName
    计划任务名，默认 AstrBot-Autostart。

.PARAMETER StartNow
    装完立刻启动一次。

.PARAMETER Remove
    删除计划任务（不卸载 AstrBot）。

.PARAMETER Status
    查看计划任务状态。

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File .\astrbot-autostart.ps1 -StartNow

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File .\astrbot-autostart.ps1 -Remove
#>
param(
    [string]$Exe = "",
    [string]$TaskName = "AstrBot-Autostart",
    [switch]$StartNow,
    [switch]$Remove,
    [switch]$Status
)

$ErrorActionPreference = "Stop"

function Find-AstrBotExe {
    $candidates = @(
        "D:\AstrBot\astrbot-desktop-tauri.exe",
        "$env:LOCALAPPDATA\Programs\AstrBot\astrbot-desktop-tauri.exe",
        "$env:LOCALAPPDATA\AstrBot\astrbot-desktop-tauri.exe",
        "$env:ProgramFiles\AstrBot\astrbot-desktop-tauri.exe",
        "${env:ProgramFiles(x86)}\AstrBot\astrbot-desktop-tauri.exe"
    )
    foreach ($path in $candidates) {
        if ($path -and (Test-Path -LiteralPath $path)) { return $path }
    }
    # 兜底：在用户目录里搜一个
    $found = Get-ChildItem -Path $env:LOCALAPPDATA, "D:\" -Filter "astrbot-desktop-tauri.exe" `
        -Recurse -ErrorAction SilentlyContinue -Depth 3 | Select-Object -First 1
    if ($found) { return $found.FullName }
    return $null
}

if ($Status) {
    $task = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
    if (-not $task) { Write-Host "没有计划任务 $TaskName（未安装自启）" -ForegroundColor Yellow; exit 0 }
    Write-Host "任务 $TaskName 存在，状态: $($task.State)" -ForegroundColor Green
    (Get-ScheduledTaskInfo -TaskName $TaskName) | Format-List LastRunTime, LastTaskResult, NextRunTime
    exit 0
}

if ($Remove) {
    $task = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
    if ($task) {
        Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
        Write-Host "已删除计划任务 $TaskName" -ForegroundColor Green
    } else {
        Write-Host "没有计划任务 $TaskName" -ForegroundColor Yellow
    }
    exit 0
}

if (-not $Exe) {
    $Exe = Find-AstrBotExe
    if (-not $Exe) {
        throw "没找到 AstrBot 可执行文件，请用 -Exe 指定，例如 -Exe 'D:\AstrBot\astrbot-desktop-tauri.exe'"
    }
}
if (-not (Test-Path -LiteralPath $Exe)) { throw "路径不存在: $Exe" }
$Exe = (Resolve-Path -LiteralPath $Exe).Path

$action = New-ScheduledTaskAction -Execute $Exe -WorkingDirectory (Split-Path -Parent $Exe)
$trigger = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
    -StartWhenAvailable -ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1)

Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger -Settings $settings `
    -Description "登录时自动启动 AstrBot（Q群机器人）" -Force | Out-Null

Write-Host "已登记计划任务 $TaskName" -ForegroundColor Green
Write-Host "  程序: $Exe"
Write-Host "  触发: 用户 $env:USERNAME 登录时（并带失败重启 3 次）"

if ($StartNow) {
    Start-ScheduledTask -TaskName $TaskName
    Write-Host "已尝试立即启动，稍等几秒到面板 http://127.0.0.1:6185 看看。" -ForegroundColor Green
}
