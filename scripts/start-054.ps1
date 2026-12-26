param(
    [int]$ApiPort = 8000,
    [int]$WebPort = 4716,
    [switch]$WithAIScientist,
    [switch]$Wait
)

$ErrorActionPreference = "Stop"
$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$BackendDir = Join-Path $RepoRoot "litreview"
$BackendPython = Join-Path $BackendDir ".venv\Scripts\python.exe"
$WebDir = Join-Path $RepoRoot "webui"
$LogDir = Join-Path $RepoRoot ".local-home\logs"
New-Item -ItemType Directory -Path $LogDir -Force | Out-Null

if (-not (Test-Path $BackendPython)) {
    throw "未找到 054 后端虚拟环境：$BackendPython。请先执行 uv venv 与 uv pip install -r litreview\requirements.txt"
}

Write-Host "=====================================================" -ForegroundColor Cyan
Write-Host "  AIScientist-054 · 科技文献检索与综述线索生成系统" -ForegroundColor Cyan
Write-Host "=====================================================" -ForegroundColor Cyan

# 若配置了 PostgreSQL（litreview/.env），确保 PostgreSQL 与 Redis 容器已就绪
$EnvFile = Join-Path $BackendDir ".env"
$UsesPostgres = $false
if (Test-Path $EnvFile) {
    $envRaw = Get-Content -LiteralPath $EnvFile -Raw -Encoding UTF8
    if ($envRaw -match '(?m)^\s*DATABASE_URL\s*=\s*postgresql') {
        $UsesPostgres = $true
    }
}
if ($UsesPostgres) {
    $pgReady = $false
    try {
        $tcp = New-Object System.Net.Sockets.TcpClient
        $ar = $tcp.BeginConnect("127.0.0.1", 5432, $null, $null)
        if ($ar.AsyncWaitHandle.WaitOne(800, $false) -and $tcp.Connected) { $pgReady = $true }
        $tcp.Close()
    } catch { $pgReady = $false }

    if (-not $pgReady) {
        Write-Host "[0/2] 检测到 PostgreSQL (5432) 未启动，正在拉起 Docker PostgreSQL + Redis..." -ForegroundColor Yellow
        $composeFile = Join-Path $RepoRoot "docker-compose.054.yml"
        if (Get-Command docker -ErrorAction SilentlyContinue) {
            docker info *> $null
            if ($LASTEXITCODE -ne 0) {
                $ddExe = @("D:\NodeQuality\DockerDesktop\Docker Desktop.exe", "C:\Program Files\Docker\Docker\Docker Desktop.exe") | Where-Object { Test-Path $_ } | Select-Object -First 1
                if ($ddExe) {
                    Start-Process -FilePath $ddExe
                    for ($i = 0; $i -lt 30; $i++) {
                        Start-Sleep -Seconds 2
                        docker info *> $null
                        if ($LASTEXITCODE -eq 0) { break }
                    }
                }
            }
            if (Test-Path $composeFile) {
                docker compose -f $composeFile up -d postgres redis | Out-Null
                for ($i = 0; $i -lt 20; $i++) {
                    Start-Sleep -Seconds 1
                    try {
                        $tcp2 = New-Object System.Net.Sockets.TcpClient
                        $ar2 = $tcp2.BeginConnect("127.0.0.1", 5432, $null, $null)
                        if ($ar2.AsyncWaitHandle.WaitOne(500, $false) -and $tcp2.Connected) { $pgReady = $true; $tcp2.Close(); break }
                        $tcp2.Close()
                    } catch {}
                }
            }
        }
        if (-not $pgReady) {
            throw "PostgreSQL (127.0.0.1:5432) 未启动，请先打开 Docker Desktop 或执行 docker compose -f docker-compose.054.yml up -d postgres redis"
        }
    }
    Write-Host "[OK] PostgreSQL (127.0.0.1:5432) 已就绪" -ForegroundColor Green
}

# 自动清理旧的 054 后端/前端进程，确保每次重启都加载最新代码
$StopScript = Join-Path $PSScriptRoot "stop-054.ps1"
if (Test-Path $StopScript) {
    & $StopScript -ApiPort $ApiPort -WebPort $WebPort
    Start-Sleep -Milliseconds 600
}

if ($WithAIScientist) {
    $aiPy = Join-Path $RepoRoot ".venv\Scripts\python.exe"
    if (Test-Path $aiPy) {
        Write-Host "[可选] 正在拉起 AIScientist 深度引擎 (http://127.0.0.1:6174)..." -ForegroundColor Yellow
        Start-Process -FilePath $aiPy -ArgumentList "-m", "imaging_scientist", "deploy", "--workdir", (Join-Path $RepoRoot "data"), "--port", "6174" `
            -WorkingDirectory $RepoRoot -WindowStyle Hidden `
            -RedirectStandardOutput (Join-Path $LogDir "aiscientist-6174.out.log") `
            -RedirectStandardError (Join-Path $LogDir "aiscientist-6174.err.log")
    }
}

Write-Host "[1/2] 启动 FastAPI 后端服务 (http://127.0.0.1:$ApiPort)..." -ForegroundColor Green
$SqliteTmpDir = Join-Path $BackendDir "storage\tmp"
New-Item -ItemType Directory -Path $SqliteTmpDir -Force | Out-Null
$env:PYTHONUTF8 = "1"
$env:SQLITE_TMPDIR = $SqliteTmpDir

$venvWorks = $false
try {
    & $BackendPython -c "import _ctypes" *> $null
    if ($LASTEXITCODE -eq 0) {
        $venvWorks = $true
    }
} catch {
    $venvWorks = $false
}
if (-not $venvWorks) {
    $cfgPath = Join-Path $BackendDir ".venv\pyvenv.cfg"
    if (Test-Path $cfgPath) {
        $homeLine = Get-Content -LiteralPath $cfgPath | Where-Object { $_ -match '^\s*home\s*=' } | Select-Object -First 1
        if ($homeLine) {
            $homeDir = ($homeLine -replace '^\s*home\s*=\s*', '').Trim()
            $basePython = Join-Path $homeDir "python.exe"
            if (Test-Path $basePython) {
                $sitePackages = Join-Path $BackendDir ".venv\Lib\site-packages"
                $env:PYTHONPATH = "$BackendDir;$sitePackages;$env:PYTHONPATH"
                $env:VIRTUAL_ENV = Join-Path $BackendDir ".venv"
                $BackendPython = $basePython
            }
        }
    }
}

$apiProc = Start-Process -FilePath $BackendPython -ArgumentList "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", "$ApiPort" `
    -WorkingDirectory $BackendDir -WindowStyle Hidden -PassThru `
    -RedirectStandardOutput (Join-Path $LogDir "litreview-api.out.log") `
    -RedirectStandardError (Join-Path $LogDir "litreview-api.err.log")

Start-Sleep -Seconds 3

if (Test-Path (Join-Path $WebDir "dist\index.html")) {
    Write-Host "[2/2] 检测到已构建的 Vue 3 生产产物 (webui\dist)，已由 FastAPI 统一托管！" -ForegroundColor Green
    Write-Host ""
    Write-Host "  访问地址：http://127.0.0.1:$ApiPort" -ForegroundColor White
    Write-Host "  API 文档：http://127.0.0.1:$ApiPort/docs" -ForegroundColor White
} else {
    Write-Host "[2/2] 启动 Vue 3 开发服务 (http://127.0.0.1:$WebPort)..." -ForegroundColor Green
    Start-Process -FilePath "npm.cmd" -ArgumentList "run", "dev" `
        -WorkingDirectory $WebDir -WindowStyle Hidden `
        -RedirectStandardOutput (Join-Path $LogDir "vue3-web.out.log") `
        -RedirectStandardError (Join-Path $LogDir "vue3-web.err.log")
    Write-Host ""
    Write-Host "  前端页面：http://127.0.0.1:$WebPort" -ForegroundColor White
    Write-Host "  后端接口：http://127.0.0.1:$ApiPort/docs" -ForegroundColor White
}

Write-Host ""
Write-Host "  演示账号：admin / admin123（文献管理员） | lead_its / 123456（团队负责人）" -ForegroundColor Gray
Write-Host "           dev_its / 123456（研发人员）   | dev_ai / 123456（跨团队隔离测试）" -ForegroundColor Gray

if ($Wait -and $apiProc) {
    Wait-Process -Id $apiProc.Id -ErrorAction SilentlyContinue
}
