$ErrorActionPreference = 'Continue'

# 统一控制台编码：Windows PowerShell 5.1 在 UTF-8/GBK 混用时中文会重影（每个汉字显示两次）或乱码。
try {
    [Console]::OutputEncoding = [System.Text.Encoding]::UTF8
    $OutputEncoding = [System.Text.Encoding]::UTF8
    $env:PYTHONIOENCODING = 'utf-8'
} catch {
}

$Root = Split-Path -Parent $PSScriptRoot
$Backend = Join-Path $Root 'backend'
$Python = Join-Path $Backend '.venv\Scripts\python.exe'
$PgData = Join-Path $Backend 'data\pgdata'
$PgPidFile = Join-Path $PgData 'postmaster.pid'
$ServicePorts = @(8000, 5173)
$DefaultPgPort = 55432
if ($env:GWA_PG_PORT) {
    try { $DefaultPgPort = [int]$env:GWA_PG_PORT } catch { }
}

function Write-Step($text) {
    Write-Host "==> $text" -ForegroundColor Cyan
}

function Get-PortRows($port) {
    $rows = @()
    $conns = Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue
    if (-not $conns) { return @() }
    foreach ($p in ($conns | Select-Object -ExpandProperty OwningProcess -Unique)) {
        $proc = Get-Process -Id $p -ErrorAction SilentlyContinue
        $cmd = ''
        try {
            $cmd = (Get-CimInstance Win32_Process -Filter "ProcessId=$p" -ErrorAction SilentlyContinue).CommandLine
        } catch {
        }
        if ($null -eq $cmd) { $cmd = '' }
        if ($cmd.Length -gt 90) { $cmd = $cmd.Substring(0, 90) + '...' }
        $procName = 'unknown'
        if ($proc) { $procName = $proc.ProcessName }
        $rows += [pscustomobject]@{
            Port    = $port
            PID     = [int]$p
            Name    = $procName
            Command = $cmd
        }
    }
    return $rows
}

function Test-TcpPort($port) {
    $client = New-Object System.Net.Sockets.TcpClient
    try {
        $async = $client.BeginConnect('127.0.0.1', $port, $null, $null)
        if (-not $async.AsyncWaitHandle.WaitOne(400)) { return $false }
        $client.EndConnect($async)
        return $true
    } catch {
        return $false
    } finally {
        $client.Close()
    }
}

function Get-LocalPgInfo {
    if (-not (Test-Path $PgPidFile)) { return $null }
    $lines = Get-Content $PgPidFile -ErrorAction SilentlyContinue
    if ($null -eq $lines -or $lines.Count -lt 4) { return $null }
    try {
        return [pscustomobject]@{ PID = [int]$lines[0]; Port = [int]$lines[3] }
    } catch {
        return $null
    }
}

function Wait-PortReleased($port, $timeoutSeconds) {
    $deadline = (Get-Date).AddSeconds($timeoutSeconds)
    while ((Get-Date) -lt $deadline) {
        if (-not (Test-TcpPort $port)) { return $true }
        Start-Sleep -Milliseconds 500
    }
    return (-not (Test-TcpPort $port))
}

function Show-Summary($title, $rows, $dbInfo) {
    Write-Host ''
    Write-Host $title -ForegroundColor Cyan
    if ($rows.Count -eq 0) {
        Write-Host '  8000 / 5173：未占用（已停止）' -ForegroundColor DarkGray
    } else {
        $rows | Format-Table Port, PID, Name, Command -AutoSize | Out-String | Write-Host
    }
    if ($null -eq $dbInfo) {
        Write-Host '  本地 PostgreSQL：未运行（已停止）' -ForegroundColor DarkGray
    } else {
        Write-Host "  本地 PostgreSQL：运行中（PID $($dbInfo.PID)，端口 $($dbInfo.Port)）" -ForegroundColor Yellow
    }
}

try {
    $Host.UI.RawUI.WindowTitle = 'groupwork-stop'
} catch {
}

Write-Host '小组作业助手 - 一键停止服务' -ForegroundColor Green
Write-Host ''

# ---------- 停止前状态 ----------
Write-Step '检查当前端口占用'
$rowsBefore = @()
foreach ($port in $ServicePorts) { $rowsBefore += @(Get-PortRows $port) }
$dbBefore = Get-LocalPgInfo
Show-Summary '停止前：' $rowsBefore $dbBefore

# ---------- 停止后端 / 前端 ----------
$targetPids = @($rowsBefore | Select-Object -ExpandProperty PID -Unique)
if ($targetPids.Count -eq 0) {
    Write-Step '8000 / 5173 已停止，跳过'
} else {
    foreach ($p in $targetPids) {
        if ($p -eq $PID) { continue }
        $proc = Get-Process -Id $p -ErrorAction SilentlyContinue
        $name = 'unknown'
        if ($proc) { $name = $proc.ProcessName }
        Write-Step "停止 $name（PID $p）及其子进程"
        & taskkill.exe /PID $p /T /F 2>$null | Out-Null
    }
}

# ---------- 停止本地 PostgreSQL ----------
if ($null -eq $dbBefore) {
    Write-Step '本地 PostgreSQL 未运行，检查残留连接串'
    if (Test-Path $Python) {
        Push-Location $Backend
        try {
            & $Python scripts\local_pg.py --stop 2>$null | Out-Null
        } finally {
            Pop-Location
        }
    }
} else {
    Write-Step "停止本地 PostgreSQL（PID $($dbBefore.PID)，端口 $($dbBefore.Port)）"
    if (-not (Test-Path $Python)) {
        Write-Host "未找到 $Python，无法调用本地 PostgreSQL 停止脚本。" -ForegroundColor Red
    } else {
        Push-Location $Backend
        try {
            & $Python scripts\local_pg.py --stop
        } finally {
            Pop-Location
        }
    }
}

# ---------- 等待端口释放 ----------
Write-Step '等待端口释放'
$portsToCheck = @($ServicePorts)
if ($null -ne $dbBefore) { $portsToCheck += $dbBefore.Port }
$portsToCheck += $DefaultPgPort
$portsToCheck = @($portsToCheck | Select-Object -Unique)

$allReleased = $true
foreach ($port in $portsToCheck) {
    if (Wait-PortReleased $port 15) {
        Write-Host "  端口 $port 已释放" -ForegroundColor Green
    } else {
        Write-Host "  端口 $port 仍被占用" -ForegroundColor Red
        $allReleased = $false
    }
}

# ---------- 停止后状态 ----------
$rowsAfter = @()
foreach ($port in $ServicePorts) { $rowsAfter += @(Get-PortRows $port) }
$dbAfter = Get-LocalPgInfo
Show-Summary '停止后：' $rowsAfter $dbAfter

Write-Host ''
if ($allReleased -and $rowsAfter.Count -eq 0 -and $null -eq $dbAfter) {
    Write-Host '所有服务已停止，端口已释放。' -ForegroundColor Green
    exit 0
}
Write-Host '仍有进程或端口未释放，请查看上方信息后手动处理。' -ForegroundColor Red
exit 1
