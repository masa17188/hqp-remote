# HQP Remote: stop it, no longer start it with Windows, remove the firewall rule. Settings stay in the folder.
param([string]$Name = 'HQP Remote', [string]$Lang = '', [switch]$NoFirewall)
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$server = Join-Path $here 'server.py'
$zh = if ($Lang) { $Lang -eq 'zh' } else { (Get-UICulture).Name -like 'zh*' }
function Say($en, $cn, $color = 'Gray') { Write-Host $(if ($zh) { $cn } else { $en }) -ForegroundColor $color }
Get-CimInstance Win32_Process -Filter "Name='pythonw.exe' OR Name='python.exe'" |
    Where-Object { $_.CommandLine -and $_.CommandLine.IndexOf($server, [StringComparison]::OrdinalIgnoreCase) -ge 0 } |
    ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue; Wait-Process -Id $_.ProcessId -Timeout 5 -ErrorAction SilentlyContinue }
# the Analog Workshop of a copy: programs of its own (folder vst)
function Stop-Workshop($dir) {
    $v = Join-Path $dir 'vst\'
    Get-CimInstance Win32_Process -Filter "Name='python.exe'" | Where-Object { $_.CommandLine -and $_.CommandLine.IndexOf($v, [StringComparison]::OrdinalIgnoreCase) -ge 0 } |
        ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue; Wait-Process -Id $_.ProcessId -Timeout 5 -ErrorAction SilentlyContinue }
}
Stop-Workshop $here
# phone casting: also a program of its own; it says goodbye to the phone apps before it ends
$cast = 18019; try { $c = Get-Content -LiteralPath (Join-Path $here 'config.json') -Raw -Encoding UTF8 -ErrorAction Stop | ConvertFrom-Json; if ($c.cast_port) { $cast = [int]$c.cast_port } } catch {}
$file = Join-Path $here 'cast.py'
$ours = @(Get-CimInstance Win32_Process -Filter "Name='pythonw.exe' OR Name='python.exe'" | Where-Object { $_.CommandLine -and $_.CommandLine.IndexOf($file, [StringComparison]::OrdinalIgnoreCase) -ge 0 })
if ($ours) {
    try { Invoke-WebRequest -UseBasicParsing "http://127.0.0.1:$cast/quit" -TimeoutSec 3 | Out-Null; Wait-Process -Id $ours.ProcessId -Timeout 5 -ErrorAction SilentlyContinue } catch {}
    $ours | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
}
# the Roon part ends by itself a moment later; wait, so that the folder can be deleted
$node = Join-Path $here 'runtime\node\node.exe'
foreach ($i in 1..10) { $n = @(Get-Process node -ErrorAction SilentlyContinue | Where-Object { $_.Path -eq $node }); if (-not $n) { break }; if ($i -eq 10) { $n | Stop-Process -Force -ErrorAction SilentlyContinue }; Start-Sleep -Milliseconds 300 }
$lnk = Join-Path ([Environment]::GetFolderPath('Startup')) "$Name.lnk"
if (Test-Path -LiteralPath $lnk) {
    # only if it belongs to this copy
    if ((New-Object -ComObject WScript.Shell).CreateShortcut($lnk).Arguments.IndexOf($server, [StringComparison]::OrdinalIgnoreCase) -ge 0) { Remove-Item -LiteralPath $lnk }
}
$rules = @($Name, "$Name casting", "$Name casting search")
if (-not $NoFirewall -and (Get-NetFirewallRule -DisplayName $rules -ErrorAction SilentlyContinue)) {
    $list = ($rules | ForEach-Object { "'" + ($_ -replace "'", "''") + "'" }) -join ','
    try { Start-Process powershell -Verb RunAs -Wait -WindowStyle Hidden -ArgumentList '-NoProfile', '-Command', "Remove-NetFirewallRule -DisplayName $list -ErrorAction SilentlyContinue" } catch {}
}
Say 'HQP Remote is stopped and no longer starts with Windows. Your settings are still in this folder; delete it if you do not need them.' 'HQP Remote 已停止，也不再随 Windows 启动。你的设置还在这个文件夹里，不需要就可以直接删除。' 'Green'
exit 0
