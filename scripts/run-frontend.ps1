param([string]$BindHost = '127.0.0.1')

$Root = Split-Path -Parent $PSScriptRoot
$Logs = Join-Path $Root 'logs'
New-Item -ItemType Directory -Force -Path $Logs | Out-Null

try {
    $Host.UI.RawUI.WindowTitle = "groupwork-frontend (${BindHost}:5173)"
} catch {
}

Set-Location (Join-Path $Root 'frontend')
# 统一控制台编码，避免 Tee-Object 写日志时中文乱码
try {
    [Console]::OutputEncoding = [System.Text.Encoding]::UTF8
    $OutputEncoding = [System.Text.Encoding]::UTF8
} catch {
}
Write-Host "前端启动中: http://${BindHost}:5173  （Ctrl+C 或关闭窗口停止）" -ForegroundColor Cyan

npm run dev -- --host $BindHost --port 5173 2>&1 |
    Tee-Object -FilePath (Join-Path $Logs 'frontend.log') -Append

Write-Host '前端进程已退出。' -ForegroundColor Yellow
