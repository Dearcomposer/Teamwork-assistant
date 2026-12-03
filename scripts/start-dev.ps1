param([switch]$Force, [switch]$Lan)

$ErrorActionPreference = 'Stop'

# 统一控制台编码：Windows PowerShell 5.1 在 UTF-8/GBK 混用时中文会重影（每个汉字显示两次）或乱码。
try {
    [Console]::OutputEncoding = [System.Text.Encoding]::UTF8
    $OutputEncoding = [System.Text.Encoding]::UTF8
    $env:PYTHONIOENCODING = 'utf-8'
} catch {
}

$Root = Split-Path -Parent $PSScriptRoot
$Backend = Join-Path $Root 'backend'
$Frontend = Join-Path $Root 'frontend'
$Logs = Join-Path $Root 'logs'
New-Item -ItemType Directory -Force -Path $Logs | Out-Null

# -Lan：监听 0.0.0.0，局域网内其他设备可通过本机内网 IP 访问（仅开发环境使用）。
$BindHost = if ($Lan) { '0.0.0.0' } else { '127.0.0.1' }
$LanIp = ''
if ($Lan) {
    # 优先取"有默认网关且已联网"的网卡，避免选中 VMware/Hyper-V 的虚拟网卡
    $active = Get-NetIPConfiguration -ErrorAction SilentlyContinue |
        Where-Object { $_.IPv4DefaultGateway -and $_.NetAdapter.Status -eq 'Up' } |
        Select-Object -First 1
    if ($active) { $LanIp = $active.IPv4Address.IPAddress }
    if (-not $LanIp) {
        $candidate = Get-NetIPAddress -AddressFamily IPv4 -ErrorAction SilentlyContinue |
            Where-Object {
                $_.IPAddress -notlike '127.*' -and
                $_.IPAddress -notlike '169.254.*' -and
                $_.SkipAsSource -eq $false
            } |
            Select-Object -First 1
        if ($candidate) { $LanIp = $candidate.IPAddress }
    }
}

$BackendUrl = 'http://127.0.0.1:8000/api/health'
$FrontendUrl = 'http://127.0.0.1:5173/'

# ---------- 编码自检 ----------
# PowerShell 5.1 会把「无 BOM 的 UTF-8」当成 GBK 解析，脚本里的中文会吞掉引号导致 ParserError。
# 这里检查同目录脚本是否缺少 BOM，提前给出修复提示，避免再次出现“字符串缺少终止符”。
function Test-ScriptEncoding {
    $bad = @()
    Get-ChildItem -Path $PSScriptRoot -Filter *.ps1 -ErrorAction SilentlyContinue | ForEach-Object {
        $bytes = [System.IO.File]::ReadAllBytes($_.FullName)
        $hasBom = $bytes.Length -ge 3 -and $bytes[0] -eq 0xEF -and $bytes[1] -eq 0xBB -and $bytes[2] -eq 0xBF
        if (-not $hasBom) {
            $text = [System.Text.Encoding]::UTF8.GetString($bytes)
            if ($text -match '[^\x00-\x7F]') { $bad += $_.Name }
        }
    }
    if ($bad.Count -gt 0) {
        Write-Host "警告：以下脚本含中文但缺少 UTF-8 BOM，PowerShell 5.1 可能解析失败：" -ForegroundColor Yellow
        Write-Host ("  " + ($bad -join ', ')) -ForegroundColor Yellow
        Write-Host '修复：$t=[IO.File]::ReadAllText($f,[Text.Encoding]::UTF8); [IO.File]::WriteAllText($f,$t,(New-Object Text.UTF8Encoding($true)))' -ForegroundColor Yellow
    }
}
Test-ScriptEncoding

# 局域网模式的防火墙辅助函数（检测 / UAC 提权创建 / 公用网络提示）
$FirewallScript = Join-Path $PSScriptRoot 'firewall.ps1'
if (Test-Path $FirewallScript) { . $FirewallScript }

function Write-Step($text) {
    Write-Host "==> $text" -ForegroundColor Cyan
}

function Test-Url($url) {
    try {
        $response = Invoke-WebRequest -UseBasicParsing -Uri $url -TimeoutSec 2
        return ($response.StatusCode -ge 200 -and $response.StatusCode -lt 500)
    } catch {
        return $false
    }
}

function Get-PortPid($port) {
    $conn = Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($conn) { return [int]$conn.OwningProcess }
    return 0
}

function Resolve-BusyPort($port, $name, $healthUrl) {
    $procId = Get-PortPid $port
    $procName = 'unknown'
    $proc = Get-Process -Id $procId -ErrorAction SilentlyContinue
    if ($proc) { $procName = $proc.ProcessName }
    Write-Host "端口 $port 已被进程 $procName (PID $procId) 占用。" -ForegroundColor Yellow
    if (Test-Url $healthUrl) {
        Write-Host "$name 已经在运行，本次直接复用。" -ForegroundColor Green
        return 'reuse'
    }
    if ($Force) {
        Stop-Process -Id $procId -Force
        Start-Sleep -Seconds 1
        Write-Host "已结束进程 $procId，端口 $port 已释放。" -ForegroundColor Yellow
        return 'start'
    }
    $answer = Read-Host "是否结束该进程以释放端口？(y/N)"
    if ($answer -match '^(y|yes)$') {
        Stop-Process -Id $procId -Force
        Start-Sleep -Seconds 1
        Write-Host "已结束进程 $procId，端口 $port 已释放。" -ForegroundColor Yellow
        return 'start'
    }
    throw "端口 $port 被占用，已取消启动。可先关闭占用进程，或运行 start.bat -Force。"
}

function Start-ServiceWindow($scriptPath, $bindHost) {
    $arguments = "-NoExit -NoProfile -ExecutionPolicy Bypass -File `"$scriptPath`" -BindHost $bindHost"
    Start-Process -FilePath 'powershell.exe' -ArgumentList $arguments -WorkingDirectory $Root | Out-Null
}

function Wait-Url($url, $timeoutSeconds) {
    $deadline = (Get-Date).AddSeconds($timeoutSeconds)
    while ((Get-Date) -lt $deadline) {
        if (Test-Url $url) { return $true }
        Start-Sleep -Seconds 1
    }
    return $false
}

function Test-TcpPort($port) {
    $client = New-Object System.Net.Sockets.TcpClient
    try {
        $async = $client.BeginConnect('127.0.0.1', $port, $null, $null)
        if (-not $async.AsyncWaitHandle.WaitOne(500)) { return $false }
        $client.EndConnect($async)
        return $true
    } catch {
        return $false
    } finally {
        $client.Close()
    }
}

function Get-UriPort($uri) {
    $match = [regex]::Match($uri, ':(\d+)/')
    if ($match.Success) { return [int]$match.Groups[1].Value }
    return 0
}

# 端口可通不代表数据库可用：必须用 pg.uri 里的用户/数据库实际连接，并校验数据目录。
# 返回 local_pg.py 的退出码：0=本项目实例可复用；3=端口被别的实例占用；4=无人监听；5=无法确认。
$LocalPgScript = Join-Path $Backend 'scripts\local_pg.py'

function Get-LocalPgStatus($python, $uri) {
    $previous = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try {
        # 捕获探测输出，避免它混进返回值（否则 $status 会变成数组，判断失效）。
        $output = & $python $LocalPgScript --check-uri $uri 2>&1
        $code = $LASTEXITCODE
        if ($null -ne $output) {
            $output | ForEach-Object { Write-Host ("  " + $_) -ForegroundColor DarkGray }
        }
        return [int]$code
    } finally {
        $ErrorActionPreference = $previous
    }
}

function Initialize-Database($python) {
    $uriFile = Join-Path $Backend 'data\pg.uri'
    $dbUrl = $env:DATABASE_URL
    $envFile = Join-Path $Backend '.env'
    if (-not $dbUrl -and (Test-Path $envFile)) {
        $dbLine = Get-Content $envFile -ErrorAction SilentlyContinue |
            Where-Object { $_ -match '^\s*DATABASE_URL\s*=\s*\S' } |
            Select-Object -Last 1
        if ($dbLine) { $dbUrl = ($dbLine -split '=', 2)[1].Trim() }
    }
    if ($dbUrl) {
        if ($dbUrl -match '^sqlite') {
            throw 'DATABASE_URL 指向 SQLite，本项目仅支持 PostgreSQL，请改为 postgresql+psycopg://...'
        }
        Write-Step '使用 DATABASE_URL 指定的 PostgreSQL'
        return
    }

    if (Test-Path $uriFile) {
        $uri = (Get-Content $uriFile -Raw).Trim()
        $port = Get-UriPort $uri
        if ($port -gt 0) {
            $status = Get-LocalPgStatus $python $uri
            # 实例可能正在启动/恢复（PostgreSQL 返回 57P03），短暂等待后再判定。
            $deadline = (Get-Date).AddSeconds(15)
            while ($status -eq 5 -and (Get-Date) -lt $deadline) {
                Start-Sleep -Seconds 1
                $status = Get-LocalPgStatus $python $uri
            }
            if ($status -eq 0) {
                Write-Step "复用已运行的本地 PostgreSQL（127.0.0.1:$port，已通过实际连接校验）"
                return
            }
            if ($status -eq 3) {
                throw "端口 $port 已被其他 PostgreSQL 实例占用：用 pg.uri 中的账号/数据库连接失败，或该实例的数据目录不是本项目的 backend\data\pgdata。为避免误连其他项目的数据库，已停止启动。请先停止占用该端口的实例，或设置 GWA_PG_PORT 换一个端口，或设置 DATABASE_URL 指向要使用的数据库。"
            }
            if ($status -eq 5) {
                throw "端口 $port 被占用但无法确认是本项目的 PostgreSQL：用 pg.uri 中的账号连接校验失败。为避免误连其他项目的数据库，已停止启动。请检查占用进程（netstat -ano | findstr :$port），或设置 DATABASE_URL 指向要使用的数据库。"
            }
            Write-Host "端口 $port 上没有 PostgreSQL 在监听（pg.uri 已过期），将重新启动本地实例。" -ForegroundColor Yellow
        }
        Remove-Item $uriFile -Force -ErrorAction SilentlyContinue
    }

    # 没有 pg.uri 时也要确认固定端口不是别的项目实例，避免 pg_ctl 启动失败后才超时。
    $dbPort = 55432
    if ($env:GWA_PG_PORT -match '^\d+$') { $dbPort = [int]$env:GWA_PG_PORT }
    if (Test-TcpPort $dbPort) {
        $defaultUri = "postgresql://postgres:@127.0.0.1:$dbPort/postgres"
        $status = Get-LocalPgStatus $python $defaultUri
        if ($status -eq 5) {
            $deadline = (Get-Date).AddSeconds(15)
            while ($status -eq 5 -and (Get-Date) -lt $deadline) {
                Start-Sleep -Seconds 1
                $status = Get-LocalPgStatus $python $defaultUri
            }
        }
        if ($status -eq 3 -or $status -eq 5) {
            throw "端口 $dbPort 已被其他 PostgreSQL 实例或进程占用（无法用本项目的账号连接校验，或实例身份不匹配）。为避免误连其他项目的数据库，已停止启动。请先停止占用该端口的实例，或设置 GWA_PG_PORT 换一个端口，或设置 DATABASE_URL 指向要使用的数据库。"
        }
        if ($status -eq 0) {
            Write-Host "端口 $dbPort 上仍是本项目的 PostgreSQL（pg.uri 缺失），直接复用。" -ForegroundColor Yellow
        }
    }

    & $python -c "import pgserver" 2>$null
    if ($LASTEXITCODE -ne 0) {
        throw '未检测到可用的 PostgreSQL：请先执行 backend\.venv\Scripts\python.exe -m pip install pgserver，或安装 Docker 后运行 docker compose up -d 并设置 DATABASE_URL。'
    }

    Write-Step '启动本地 PostgreSQL 窗口（首次运行需初始化数据目录）'
    Start-ServiceWindow (Join-Path $PSScriptRoot 'run-pg.ps1')

    $deadline = (Get-Date).AddSeconds(180)
    while ((Get-Date) -lt $deadline) {
        if (Test-Path $uriFile) {
            $uri = (Get-Content $uriFile -Raw).Trim()
            $port = Get-UriPort $uri
            if ($port -gt 0) {
                $status = Get-LocalPgStatus $python $uri
                if ($status -eq 0) {
                    Write-Step "本地 PostgreSQL 已就绪（127.0.0.1:$port，已通过实际连接校验）"
                    return
                }
                if ($status -eq 3) {
                    throw "端口 $port 被其他 PostgreSQL 实例占用：启动过程中检测到该端口上的数据库不是本项目实例。请停止占用该端口的实例后重试，或设置 GWA_PG_PORT 换一个端口。"
                }
            }
        }
        Start-Sleep -Seconds 1
    }
    throw '本地 PostgreSQL 启动超时。请查看 logs\postgres-server.log 与 logs\postgres-console.log；常见原因是杀毒软件干扰或共享内存受限，可将 backend\data、backend\logs、backend\.venv 加入排除项，或改用 Docker / 正式 PostgreSQL 并设置 DATABASE_URL。'
}

# ---------- 依赖检查 ----------
Write-Step '检查运行环境'
if (-not (Get-Command node -ErrorAction SilentlyContinue)) {
    throw '未找到 node，请先安装 Node.js 18+ 并加入 PATH。'
}
if (-not (Get-Command npm -ErrorAction SilentlyContinue)) {
    throw '未找到 npm，请先安装 Node.js 18+ 并加入 PATH。'
}

$python = Join-Path $Backend '.venv\Scripts\python.exe'
if (-not (Test-Path $python)) {
    Write-Step '未找到后端虚拟环境，正在创建 backend\.venv ...'
    Push-Location $Backend
    try {
        if (Get-Command py -ErrorAction SilentlyContinue) {
            & py -3 -m venv .venv
        } else {
            & python -m venv .venv
        }
    } finally {
        Pop-Location
    }
    if (-not (Test-Path $python)) {
        throw '创建虚拟环境失败，请确认已安装 Python 3.11+ 并加入 PATH。'
    }
}

& $python -c "import uvicorn" 2>$null
if ($LASTEXITCODE -ne 0) {
    Write-Step '安装后端依赖（requirements.txt）...'
    Push-Location $Backend
    try {
        & $python -m pip install -r requirements.txt
        if ($LASTEXITCODE -ne 0) { throw '后端依赖安装失败，请检查网络或 pip 源。' }
    } finally {
        Pop-Location
    }
}

if (-not (Test-Path (Join-Path $Frontend 'node_modules'))) {
    Write-Step '安装前端依赖（npm install）...'
    Push-Location $Frontend
    try {
        & npm install
        if ($LASTEXITCODE -ne 0) { throw '前端依赖安装失败，请检查网络或 npm 源。' }
    } finally {
        Pop-Location
    }
}

# ---------- 数据库 ----------
Initialize-Database $python

# ---------- 端口处理 ----------
$backendMode = 'start'
$frontendMode = 'start'

if ((Get-PortPid 8000) -ne 0) {
    if ($Lan) {
        # 局域网模式必须监听 0.0.0.0，本机回环监听的服务要重启才能被外部访问
        $busy = Get-PortPid 8000
        Stop-Process -Id $busy -Force -ErrorAction SilentlyContinue
        Start-Sleep -Seconds 1
        Write-Host '已结束占用 8000 的旧后端进程，按局域网模式重新监听。' -ForegroundColor Yellow
    } else {
        $backendMode = Resolve-BusyPort 8000 '后端' $BackendUrl
    }
}
if ((Get-PortPid 5173) -ne 0) {
    if ($Lan) {
        $busy = Get-PortPid 5173
        Stop-Process -Id $busy -Force -ErrorAction SilentlyContinue
        Start-Sleep -Seconds 1
        Write-Host '已结束占用 5173 的旧前端进程，按局域网模式重新监听。' -ForegroundColor Yellow
    } else {
        $frontendMode = Resolve-BusyPort 5173 '前端' $FrontendUrl
    }
}

# ---------- 启动 ----------
if ($Lan) {
    if (Get-Command Ensure-LanFirewall -ErrorAction SilentlyContinue) {
        Ensure-LanFirewall -Port 5173
    }
    if (Get-Command Test-NetworkCategory -ErrorAction SilentlyContinue) {
        Test-NetworkCategory
    }
}
if ($backendMode -eq 'start') {
    Write-Step "启动后端窗口（${BindHost}:8000）"
    Start-ServiceWindow (Join-Path $PSScriptRoot 'run-backend.ps1') $BindHost
}
if ($frontendMode -eq 'start') {
    Write-Step "启动前端窗口（${BindHost}:5173）"
    Start-ServiceWindow (Join-Path $PSScriptRoot 'run-frontend.ps1') $BindHost
}

Write-Step '等待服务就绪（最多 120 秒）'
$backendReady = Wait-Url $BackendUrl 120
$frontendReady = Wait-Url $FrontendUrl 120

Write-Host ''
if ($backendReady -and $frontendReady) {
    Write-Host '小组作业助手已启动' -ForegroundColor Green
} else {
    Write-Host '服务启动未完全成功，请查看日志排查。' -ForegroundColor Red
}
Write-Host "前端: http://127.0.0.1:5173/"
Write-Host "后端: http://127.0.0.1:8000/  （接口文档 http://127.0.0.1:8000/docs）"
if ($Lan) {
    Write-Host ''
    if ($LanIp) {
        Write-Host "局域网访问: http://${LanIp}:5173/  （同一 WiFi/内网的成员用这个地址）" -ForegroundColor Green
    } else {
        Write-Host '未能自动识别本机内网 IP，请在「网络和共享中心」查看后使用 http://<本机IP>:5173/' -ForegroundColor Yellow
    }
    Write-Host '注意：仅限可信内网；如果需要公网访问，请使用隧道或正式部署（Nginx + HTTPS）。' -ForegroundColor Yellow
}
Write-Host "日志: $Logs\backend.log"
Write-Host "      $Logs\frontend.log"
Write-Host "      $Logs\postgres-server.log（PostgreSQL 服务端）"
Write-Host "      $Logs\postgres-console.log（启动脚本输出）"
Write-Host ''
Write-Host '提示: 推荐双击 stop.bat 一次性停止服务并释放 8000/5173/数据库端口；关闭后端或前端窗口也会停止对应进程。'

if (-not ($backendReady -and $frontendReady)) {
    exit 1
}
