param([string]$BindHost = '127.0.0.1')

$Root = Split-Path -Parent $PSScriptRoot
$Logs = Join-Path $Root 'logs'
New-Item -ItemType Directory -Force -Path $Logs | Out-Null

try {
    $Host.UI.RawUI.WindowTitle = "groupwork-backend (${BindHost}:8000)"
} catch {
}

Set-Location (Join-Path $Root 'backend')
# 统一控制台编码，避免 Tee-Object 写日志时中文乱码；同时让 Python 子进程按 UTF-8 输出。
try {
    [Console]::OutputEncoding = [System.Text.Encoding]::UTF8
    $OutputEncoding = [System.Text.Encoding]::UTF8
    $env:PYTHONIOENCODING = 'utf-8'
} catch {
}
Write-Host "后端启动中: http://${BindHost}:8000  （Ctrl+C 或关闭窗口停止）" -ForegroundColor Cyan

$env:HOST = $BindHost
& .\.venv\Scripts\python.exe -m app.run 2>&1 |
    Tee-Object -FilePath (Join-Path $Logs 'backend.log') -Append

Write-Host '后端进程已退出。' -ForegroundColor Yellow
