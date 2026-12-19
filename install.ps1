# HQP Remote 安装 / Install
# 开机自动运行 + 立即启动 + （可选）防火墙放行局域网
$ErrorActionPreference = 'Stop'
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$server = Join-Path $here 'server.py'

function Find-Python {
    $cands = @()
    $code = "import sys;print(sys.executable if sys.version_info>=(3,8) else '')"
    foreach ($try in @({ py -3 -c $code }, { python -c $code })) {
        try {
            $exe = (& $try 2>$null | Select-Object -First 1)
            if ($exe) { $exe = $exe.Trim() }
            if ($LASTEXITCODE -eq 0 -and $exe -and (Test-Path $exe) -and $exe -notmatch 'WindowsApps') { $cands += $exe }
        } catch {}
    }
    foreach ($e in $cands) {
        $w = Join-Path (Split-Path $e) 'pythonw.exe'
        if (Test-Path $w) { return $w }
    }
    return $null
}

Write-Host '== HQP Remote 安装 / Install ==' -ForegroundColor Cyan
$pyw = Find-Python
if (-not $pyw) {
    Write-Host '没找到 Python 3.8 以上版本。请先从 https://www.python.org/downloads/ 安装（勾选 "Add python.exe to PATH"），再运行本安装。' -ForegroundColor Yellow
    Write-Host 'Python 3.8+ not found. Install it from https://www.python.org/downloads/ (tick "Add python.exe to PATH"), then run this again.'
    exit 1
}
Write-Host "Python: $pyw"

# config.json
$cfg = Join-Path $here 'config.json'
if (-not (Test-Path $cfg)) { Copy-Item (Join-Path $here 'config.example.json') $cfg }
$port = 8765
try { $port = [int]((Get-Content $cfg -Raw -Encoding UTF8 | ConvertFrom-Json).port) } catch {}

# HQPlayer
$hqp = Get-ChildItem "$env:ProgramFiles\Signalyst" -Filter 'HQPlayer*Desktop.exe' -Recurse -ErrorAction SilentlyContinue | Select-Object -First 1
if ($hqp) { Write-Host "HQPlayer: $($hqp.FullName)" } else { Write-Host '没找到 HQPlayer Desktop，请在 config.json 里填写 hqplayer_exe / HQPlayer Desktop not found: set hqplayer_exe in config.json' -ForegroundColor Yellow }

# stop an old instance of this copy
Get-CimInstance Win32_Process -Filter "Name='pythonw.exe' OR Name='python.exe'" |
    Where-Object { $_.CommandLine -and $_.CommandLine -like "*$server*" } |
    ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }

# autostart shortcut
$lnk = Join-Path ([Environment]::GetFolderPath('Startup')) 'HQP Remote.lnk'
$ws = New-Object -ComObject WScript.Shell
$s = $ws.CreateShortcut($lnk)
$s.TargetPath = $pyw
$s.Arguments = "-I `"$server`""
$s.WorkingDirectory = $here
$s.Description = 'HQP Remote (phone remote for HQPlayer)'
$s.Save()
Write-Host "开机自动运行已设置 / Autostart: $lnk"

# start now
Start-Process -FilePath $pyw -ArgumentList '-I', "`"$server`"" -WorkingDirectory $here
Start-Sleep 2
try { Invoke-WebRequest -UseBasicParsing "http://127.0.0.1:$port/" -TimeoutSec 5 | Out-Null; Write-Host '已启动 / Running' -ForegroundColor Green }
catch { Write-Host "启动失败，端口 $port 可能被占用 / Failed to start (port $port in use?)" -ForegroundColor Red }

# firewall (optional, needs admin)
$ans = Read-Host "是否让 Windows 防火墙放行局域网访问端口 $port？需要管理员确认 / Allow LAN access to port $port in Windows Firewall (needs admin)? [Y/n]"
if ($ans -eq '' -or $ans -match '^[yY]') {
    $cmd = "Remove-NetFirewallRule -DisplayName 'HQP Remote' -ErrorAction SilentlyContinue; " +
           "New-NetFirewallRule -DisplayName 'HQP Remote' -Direction Inbound -Action Allow -Protocol TCP -LocalPort $port -RemoteAddress LocalSubnet -Profile Any | Out-Null"
    try { Start-Process powershell -Verb RunAs -Wait -ArgumentList '-NoProfile', '-Command', $cmd; Write-Host '防火墙规则已添加 / Firewall rule added' }
    catch { Write-Host '已取消 / Skipped' }
}

$ips = Get-NetIPAddress -AddressFamily IPv4 -ErrorAction SilentlyContinue |
    Where-Object { $_.IPAddress -notmatch '^(127\.|169\.254\.)' -and $_.PrefixOrigin -ne 'WellKnown' } | Select-Object -ExpandProperty IPAddress
Write-Host ''
Write-Host '手机连同一个 WiFi，用浏览器打开 / On your phone (same Wi-Fi) open:' -ForegroundColor Cyan
foreach ($ip in $ips) { Write-Host "   http://${ip}:$port" }
Write-Host '然后"添加到主屏幕" / then "Add to Home screen".'
