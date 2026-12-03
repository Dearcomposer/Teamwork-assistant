$Root = Split-Path -Parent $PSScriptRoot
$Logs = Join-Path $Root 'logs'
New-Item -ItemType Directory -Force -Path $Logs | Out-Null

try {
    $Host.UI.RawUI.WindowTitle = 'groupwork-postgres (local PostgreSQL)'
} catch {
}

Set-Location (Join-Path $Root 'backend')
Write-Host 'Starting local PostgreSQL (fixed port 55432 by default). Keep this window open. Ctrl+C to stop.' -ForegroundColor Cyan
Write-Host 'Server log: logs\postgres-server.log   Console log: logs\postgres-console.log' -ForegroundColor DarkGray

# 注意：服务端日志由 pg_ctl -l 写入 postgres-server.log；
# 这里只重定向 Python 自身的控制台输出，两个文件绝不重叠，避免 Windows 共享冲突。
& .\.venv\Scripts\python.exe -u scripts\local_pg.py 2>&1 |
    Tee-Object -FilePath (Join-Path $Logs 'postgres-console.log') -Append

Write-Host 'Local PostgreSQL window exited.' -ForegroundColor Yellow
