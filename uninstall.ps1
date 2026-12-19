# HQP Remote 卸载 / Uninstall
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$server = Join-Path $here 'server.py'
Get-CimInstance Win32_Process -Filter "Name='pythonw.exe' OR Name='python.exe'" |
    Where-Object { $_.CommandLine -and $_.CommandLine -like "*$server*" } |
    ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
$lnk = Join-Path ([Environment]::GetFolderPath('Startup')) 'HQP Remote.lnk'
if (Test-Path $lnk) { Remove-Item $lnk }
if (Get-NetFirewallRule -DisplayName 'HQP Remote' -ErrorAction SilentlyContinue) {
    try { Start-Process powershell -Verb RunAs -Wait -ArgumentList '-NoProfile', '-Command', "Remove-NetFirewallRule -DisplayName 'HQP Remote'" } catch {}
}
Write-Host '已卸载（文件夹可以直接删除）/ Uninstalled (you can delete this folder now).'
