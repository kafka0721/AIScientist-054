param(
    [int]$ApiPort = 8000,
    [int]$WebPort = 4716
)

$ErrorActionPreference = "SilentlyContinue"
$killed = New-Object System.Collections.Generic.HashSet[int]

# 1. 按监听端口精准结束占用 8000 的旧 054 后端进程；
#    对 4716 仅清理 054 的 Vite 开发服，避免误杀原版 AIScientist WebUI (webui_legacy_nextjs)
$apiConns = Get-NetTCPConnection -LocalPort $ApiPort -State Listen -ErrorAction SilentlyContinue
foreach ($c in $apiConns) {
    if ($c.OwningProcess -gt 0 -and $killed.Add([int]$c.OwningProcess)) {
        Stop-Process -Id $c.OwningProcess -Force -ErrorAction SilentlyContinue
    }
}
$webConns = Get-NetTCPConnection -LocalPort $WebPort -State Listen -ErrorAction SilentlyContinue
foreach ($c in $webConns) {
    if ($c.OwningProcess -gt 0) {
        $procInfo = Get-CimInstance Win32_Process -Filter "ProcessId=$($c.OwningProcess)" -ErrorAction SilentlyContinue
        $cmdLine = if ($procInfo) { [string]$procInfo.CommandLine } else { "" }
        if ($cmdLine -and ($cmdLine -notmatch "webui_legacy_nextjs") -and ($cmdLine -match "vite")) {
            if ($killed.Add([int]$c.OwningProcess)) {
                Stop-Process -Id $c.OwningProcess -Force -ErrorAction SilentlyContinue
            }
        }
    }
}

# 2. 按命令行兜底清理残留进程
$procs = Get-CimInstance Win32_Process -ErrorAction SilentlyContinue | Where-Object {
    ($_.CommandLine -match "app\.main:app") -or
    ($_.CommandLine -match "aiscientist-litreview-054") -or
    ($_.CommandLine -match "vite.*$WebPort")
}
foreach ($p in $procs) {
    if ($p.ProcessId -gt 0 -and $killed.Add([int]$p.ProcessId)) {
        Stop-Process -Id $p.ProcessId -Force -ErrorAction SilentlyContinue
    }
}

Write-Host "Stopped $($killed.Count) AIScientist-054 process(es)." -ForegroundColor Yellow
