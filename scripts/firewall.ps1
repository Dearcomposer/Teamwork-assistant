# 局域网模式防火墙辅助函数（由 start-dev.ps1 以点源方式加载）
# 只在 -Lan 模式下调用；普通启动不会修改任何防火墙规则。

function Test-LanFirewallRule {
    param([int]$Port)

    # 查找「入站 + 允许 + 已启用 + TCP + 指定端口 + 含 Private 配置」的规则
    $rules = Get-NetFirewallRule -Direction Inbound -Action Allow -Enabled True -ErrorAction SilentlyContinue
    foreach ($rule in $rules) {
        if ($rule.Profile -notmatch 'Private|Any') { continue }
        try {
            $filter = $rule | Get-NetFirewallPortFilter
            $protocol = "$($filter.Protocol)"
            if ($protocol -ne 'TCP' -and $protocol -ne '6') { continue }
            $ports = "$($filter.LocalPort)" -split '[\s,]+'
            if ($ports -contains "$Port") { return $rule }
        } catch {
            continue
        }
    }
    return $null
}

function Ensure-LanFirewall {
    param([int]$Port)

    if ($null -ne (Test-LanFirewallRule -Port $Port)) {
        $existing = Test-LanFirewallRule -Port $Port
        Write-Host "已存在 TCP $Port 的入站放行规则（$($existing.DisplayName)），跳过创建。" -ForegroundColor Green
        return
    }

    $ruleName = "GroupWork Assistant (TCP $Port)"
    $inner = "New-NetFirewallRule -DisplayName '$ruleName' -Direction Inbound -Protocol TCP -LocalPort $Port -Action Allow -Profile Private -ErrorAction Stop | Out-Null"

    Write-Host "缺少 TCP $Port 的入站放行规则，正在请求管理员权限创建…" -ForegroundColor Cyan
    try {
        $elevated = Start-Process -FilePath 'powershell.exe' -Verb RunAs -Wait -PassThru -ErrorAction Stop -ArgumentList @(
            '-NoProfile', '-ExecutionPolicy', 'Bypass', '-WindowStyle', 'Hidden', '-Command', $inner
        )
        if ($elevated.ExitCode -eq 0 -and $null -ne (Test-LanFirewallRule -Port $Port)) {
            Write-Host "已添加防火墙入站规则（TCP $Port，仅专用网络）。" -ForegroundColor Green
            return
        }
        Write-Host "创建防火墙规则失败（提权进程退出码 $($elevated.ExitCode)），继续启动。" -ForegroundColor Yellow
    } catch {
        Write-Host '未获得管理员授权，已跳过防火墙配置，继续启动。' -ForegroundColor Yellow
    }

    Write-Host '其他设备若无法访问，请手动在管理员 PowerShell 中执行：' -ForegroundColor Yellow
    Write-Host "  New-NetFirewallRule -DisplayName '$ruleName' -Direction Inbound -Protocol TCP -LocalPort $Port -Action Allow -Profile Private" -ForegroundColor Yellow
}

function Test-NetworkCategory {
    # Private 规则在「公用」网络上不生效，提前提示用户切换网络配置文件
    $profiles = Get-NetConnectionProfile -ErrorAction SilentlyContinue |
        Where-Object { $_.IPv4Connectivity -ne 'Disconnected' }
    if (-not $profiles) { return }
    $public = $profiles | Where-Object { $_.NetworkCategory -eq 'Public' }
    if ($public) {
        $names = ($public | ForEach-Object { $_.Name }) -join '、'
        Write-Host "提示：当前网络「$names」被识别为公用（Public），专用网络的防火墙规则在该网络上不生效。" -ForegroundColor Yellow
        Write-Host '      请到「设置 → 网络和 Internet → 属性」把网络配置文件改为「专用」，其他设备才能访问。' -ForegroundColor Yellow
    }
}
