param(
    [int]$Port = $(if ($env:AGENT_OFFICE_PORT) { [int]$env:AGENT_OFFICE_PORT } else { 3100 }),
    [string]$BindHost = $(if ($env:AGENT_OFFICE_HOST) { $env:AGENT_OFFICE_HOST } else { "0.0.0.0" })
)

$Root = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
Set-Location $Root

$LanIp = (Get-NetIPAddress -AddressFamily IPv4 -ErrorAction SilentlyContinue |
    Where-Object { $_.IPAddress -notlike "127.*" -and $_.IPAddress -notlike "169.254.*" } |
    Select-Object -First 1 -ExpandProperty IPAddress)

Write-Host "==================================================" -ForegroundColor Cyan
Write-Host "  AgentOffice Core 启动中 (Windows PowerShell)" -ForegroundColor Cyan
Write-Host "  本机工作台: http://127.0.0.1:$Port/"
if ($LanIp) {
    Write-Host "  手机端 IM : http://${LanIp}:$Port/im"
    Write-Host "  办公室大屏: http://${LanIp}:$Port/tv"
}
Write-Host "  默认管理员: admin / admin123"
Write-Host "==================================================" -ForegroundColor Cyan

python server.py --host $BindHost --port $Port
