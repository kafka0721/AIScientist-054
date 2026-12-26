param(
    [string]$RepoRoot = "",
    [int]$WebUiPort = 4716,
    [int]$BackendPort = 6174
)

$ErrorActionPreference = "Stop"

if (-not $RepoRoot) {
    $RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
}
$RepoRoot = (Resolve-Path $RepoRoot).Path.TrimEnd("\\")
$runtimeDir = Join-Path $RepoRoot ".imaging-scientist-runtime"

$venvRoot = Join-Path $RepoRoot ".venv"
$pythonExe = Join-Path $venvRoot "Scripts\python.exe"
$stopper = Join-Path $PSScriptRoot "stop-webui.py"
if (-not (Test-Path $pythonExe) -or -not (Test-Path $stopper)) {
    throw "The Imaging Scientist Python runtime or stop helper is missing."
}

$venvWorks = $false
try {
    & $pythonExe -c "import psutil" *> $null
    if ($LASTEXITCODE -eq 0) {
        $venvWorks = $true
    }
} catch {
    $venvWorks = $false
}
if (-not $venvWorks) {
    $cfgPath = Join-Path $venvRoot "pyvenv.cfg"
    if (Test-Path $cfgPath) {
        $homeLine = Get-Content -LiteralPath $cfgPath | Where-Object { $_ -match '^\s*home\s*=' } | Select-Object -First 1
        if ($homeLine) {
            $homeDir = ($homeLine -replace '^\s*home\s*=\s*', '').Trim()
            $basePython = Join-Path $homeDir "python.exe"
            if (Test-Path $basePython) {
                $env:PYTHONPATH = "$(Join-Path $venvRoot 'Lib\site-packages');$env:PYTHONPATH"
                $pythonExe = $basePython
            }
        }
    }
}

& $pythonExe $stopper $RepoRoot
$stopExitCode = $LASTEXITCODE

foreach ($name in @("workspace-supervisor.json", "workspace-switch.json", "langgraph_dev.pid", "langgraph_dev.workspace.json")) {
    Remove-Item -LiteralPath (Join-Path $runtimeDir $name) -Force -ErrorAction SilentlyContinue
}

if ($stopExitCode -ne 0) {
    throw "One or more Imaging Scientist processes could not be stopped."
}
