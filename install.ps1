# HQP Remote: one-click installation
# Checks the parts, allows the phone through the firewall (one Windows question), starts the service,
# makes it start with Windows and opens a page with a QR code for the phone. Nothing is downloaded.
param([string]$Name = 'HQP Remote', [string]$Lang = '', [switch]$NoFirewall, [switch]$NoBrowser)
$ErrorActionPreference = 'Stop'
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$server = Join-Path $here 'server.py'
$zh = if ($Lang) { $Lang -eq 'zh' } else { (Get-UICulture).Name -like 'zh*' }
function Say($en, $cn, $color = 'Gray') { Write-Host $(if ($zh) { $cn } else { $en }) -ForegroundColor $color }
function Stop-Here($en, $cn) { Write-Host ''; Say $en $cn 'Yellow'; exit 1 }

Write-Host ''
Say '== Installing HQP Remote ==' '== 安装 HQP Remote ==' 'Cyan'

# 1. a real folder, not the preview of the zip
if (-not (Test-Path -LiteralPath $server) -or $here -match '\\Temp\\.*\.zip') {
    Stop-Here 'Please unpack the whole zip first (right-click > Extract All), then double-click install.bat in the new folder.' '请先把整个压缩包解压（右键 → 全部解压缩），再到解压出来的文件夹里双击 install.bat。'
}
$cfg = Join-Path $here 'config.json'
try { if (-not (Test-Path -LiteralPath $cfg)) { Copy-Item -LiteralPath (Join-Path $here 'config.example.json') $cfg } else { $f = [IO.File]::OpenWrite($cfg); $f.Close() } }
catch { Stop-Here "This folder cannot be written to. Move it, e.g. to D:\HQP-Remote, and try again: $here" "这个文件夹不能写入。请移到别处（比如 D:\HQP-Remote）再试：$here" }
$port = 8765; $cast = 18019
try { $c = Get-Content -LiteralPath $cfg -Raw -Encoding UTF8 | ConvertFrom-Json; if ($c.port) { $port = [int]$c.port }; if ($c.cast_port) { $cast = [int]$c.cast_port } }
catch { Stop-Here 'config.json has a typing error. Correct it, or delete the file to start with the standard settings.' 'config.json 写错了。请改正，或者删掉它，用默认设置重新安装。' }

# files from a downloaded zip are marked; without this Windows would ask at every start
Get-ChildItem -LiteralPath $here -Recurse -File -ErrorAction SilentlyContinue | Unblock-File -ErrorAction SilentlyContinue

# 2. Python: the copy that comes with the release, or an installed one (3.8 or newer)
function Find-Python {
    $own = Join-Path $here 'runtime\python'
    if (Test-Path -LiteralPath "$own\pythonw.exe") {
        try { $v = & "$own\python.exe" -I -c 'import ssl,ctypes,sys;print(sys.version_info[0])' 2>$null; if ("$v".Trim() -eq '3') { return "$own\pythonw.exe" } } catch {}
    }
    $code = "import sys;print(sys.executable if sys.version_info>=(3,8) else '')"
    foreach ($try in @({ py -3 -c $code }, { python -c $code })) {
        try {
            $exe = "$(& $try 2>$null | Select-Object -First 1)".Trim()
            if ($exe -and $exe -notmatch 'WindowsApps') { $w = Join-Path (Split-Path $exe) 'pythonw.exe'; if (Test-Path -LiteralPath $w) { return $w } }
        } catch {}
    }
}
$pyw = Find-Python
if (-not $pyw) { Stop-Here 'Python is missing. Use HQP-Remote-v1.2.2.zip from the Releases page (it brings its own), or install Python 3.8 or newer from python.org.' '缺少 Python。请用 Releases 页面里的 HQP-Remote-v1.2.2.zip（自带 Python），或者从 python.org 安装 3.8 以上的版本。' }
Say '[1/4] Program files are complete' '[1/4] 程序文件完整' 'Green'

# 3. an older copy that is still running
function Stop-Copy($id) { Stop-Process -Id $id -Force -ErrorAction SilentlyContinue; Wait-Process -Id $id -Timeout 5 -ErrorAction SilentlyContinue }
Get-CimInstance Win32_Process -Filter "Name='pythonw.exe' OR Name='python.exe'" |
    Where-Object { $_.CommandLine -and $_.CommandLine.IndexOf($server, [StringComparison]::OrdinalIgnoreCase) -ge 0 } | ForEach-Object { Stop-Copy $_.ProcessId }
# the Analog Workshop of a copy: programs of its own (folder vst)
function Stop-Workshop($dir) {
    $v = Join-Path $dir 'vst\'
    Get-CimInstance Win32_Process -Filter "Name='python.exe'" | Where-Object { $_.CommandLine -and $_.CommandLine.IndexOf($v, [StringComparison]::OrdinalIgnoreCase) -ge 0 } |
        ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue; Wait-Process -Id $_.ProcessId -Timeout 5 -ErrorAction SilentlyContinue }
}
Stop-Workshop $here
# phone casting of a copy: also a program of its own (cast.py)
function Stop-Casting($dir) {
    $f = Join-Path $dir 'cast.py'
    Get-CimInstance Win32_Process -Filter "Name='pythonw.exe' OR Name='python.exe'" | Where-Object { $_.CommandLine -and $_.CommandLine.IndexOf($f, [StringComparison]::OrdinalIgnoreCase) -ge 0 } | ForEach-Object { Stop-Copy $_.ProcessId }
}
Stop-Casting $here
function Get-Ping { try { (Invoke-WebRequest -UseBasicParsing "http://127.0.0.1:$port/api/ping" -TimeoutSec 3).Content | ConvertFrom-Json } catch {} }
$busy = Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue | Select-Object -First 1
if ($busy) {
    $p = Get-CimInstance Win32_Process -Filter "ProcessId=$($busy.OwningProcess)"
    if ((Get-Ping).app -eq 'hqp-remote' -and $p.Name -like 'python*') {
        $old = if ($p.CommandLine -match '([A-Za-z]:\\[^"]*)\\server\.py') { $Matches[1] } else { $p.CommandLine }
        Say "      An older copy was running and is stopped now. Your settings are still in its folder: $old" "      已停止正在运行的旧版本。原来的设置还在它的文件夹里：$old" 'Yellow'
        Stop-Copy $p.ProcessId
        if ($p.CommandLine -match '([A-Za-z]:\\[^"]*)\\server\.py') { $dir = $Matches[1]; Stop-Workshop $dir; Stop-Casting $dir }
    } else { Stop-Here "Port $port is used by another program ($($p.Name)). Write another number for `"port`" in config.json, e.g. 8770, and run install.bat again." "端口 $port 被别的程序占用（$($p.Name)）。请在 config.json 里把 port 改成别的数字，比如 8770，再运行一次 install.bat。" }
}

# 4. firewall, before the start: otherwise Windows shows a second question of its own
# three rules, one question: the page, and for phone casting (off until it is switched on) its port and the search of the phone apps
$casting = "$Name casting"; $search = "$Name casting search"
function Test-One($title, $number, $program) {
    foreach ($r in @(Get-NetFirewallRule -DisplayName $title -ErrorAction SilentlyContinue | Where-Object { "$($_.Enabled)" -eq 'True' -and "$($_.Action)" -eq 'Allow' })) {
        if (($r | Get-NetFirewallPortFilter).LocalPort -contains "$number" -and (-not $program -or ($r | Get-NetFirewallApplicationFilter).Program -eq $program)) { return $true }
    }
    return $false
}
function Test-Rule { (Test-One $Name $port) -and (Test-One $casting $cast) -and (Test-One $search 1900 $pyw) }
$open = $NoFirewall -or (Test-Rule)
if (-not $open) {
    Say '[2/4] Windows asks once for permission: choose Yes, so that your phone can connect (home network only)' '[2/4] Windows 会询问一次：请点"是"，手机才能连上（只允许家里的网络）' 'Cyan'
    $q = { param($s) $s -replace "'", "''" }
    $cmd = "Get-NetFirewallApplicationFilter -Program '$(& $q $pyw)' -ErrorAction SilentlyContinue | Get-NetFirewallRule | Where-Object { `$_.Action -eq 'Block' -and '$(& $q $pyw)' -like '*\runtime\python\*' } | Remove-NetFirewallRule; " +
           "Remove-NetFirewallRule -DisplayName '$(& $q $Name)','$(& $q $casting)','$(& $q $search)' -ErrorAction SilentlyContinue; " +
           "New-NetFirewallRule -DisplayName '$(& $q $Name)' -Direction Inbound -Action Allow -Protocol TCP -LocalPort $port -RemoteAddress LocalSubnet -Profile Any | Out-Null; " +
           "New-NetFirewallRule -DisplayName '$(& $q $casting)' -Direction Inbound -Action Allow -Protocol TCP -LocalPort $cast -RemoteAddress LocalSubnet -Profile Any | Out-Null; " +
           "New-NetFirewallRule -DisplayName '$(& $q $search)' -Direction Inbound -Action Allow -Protocol UDP -LocalPort 1900 -Program '$(& $q $pyw)' -RemoteAddress LocalSubnet -Profile Any | Out-Null"
    try { Start-Process powershell -Verb RunAs -Wait -WindowStyle Hidden -ArgumentList '-NoProfile', '-EncodedCommand', ([Convert]::ToBase64String([Text.Encoding]::Unicode.GetBytes($cmd))) } catch {}
    $open = Test-One $Name $port
}
if ($open) { Say '[2/4] The phone may connect' '[2/4] 已允许手机连接' 'Green' }
else { Say '[2/4] Not allowed: the phone will probably not get through. Run install.bat again and choose Yes.' '[2/4] 没有允许：手机很可能连不上。需要时再运行一次 install.bat，并点"是"。' 'Yellow' }

# 5. start with Windows, and now
$s = (New-Object -ComObject WScript.Shell).CreateShortcut((Join-Path ([Environment]::GetFolderPath('Startup')) "$Name.lnk"))
$s.TargetPath = $pyw; $s.Arguments = "-I `"$server`""; $s.WorkingDirectory = $here; $s.Description = 'HQP Remote (phone remote for HQPlayer)'
$s.Save()
Say '[3/4] Starts with Windows' '[3/4] 已设为随 Windows 启动' 'Green'
Start-Process -FilePath $pyw -ArgumentList '-I', "`"$server`"" -WorkingDirectory $here
$up = $false; foreach ($i in 1..40) { if ((Get-Ping).app -eq 'hqp-remote') { $up = $true; break }; Start-Sleep -Milliseconds 500 }
if (-not $up) { Stop-Here "The service did not start. Please report this with the file hqp-remote.log: https://github.com/masa17188/hqplayer-remote/issues" "服务没有启动。请把 hqp-remote.log 这个文件发到：https://github.com/masa17188/hqplayer-remote/issues" }
Say '[4/4] Running' '[4/4] 已启动' 'Green'

# 6. the page with the QR code
$page = "http://127.0.0.1:$port/start"
Write-Host ''
Say "Done. Scan the QR code in the browser with your phone. The same page: $page" "装好了。请用手机扫描浏览器里的二维码。随时可以再打开：$page" 'Cyan'
if (-not $NoBrowser) { try { Start-Process $page } catch {} }
exit 0
