$ErrorActionPreference = "Stop"
$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$StorageDir = Join-Path $RepoRoot "litreview\storage"
$BackendPython = Join-Path $RepoRoot "litreview\.venv\Scripts\python.exe"

Write-Host "正在停止现有 054 服务..." -ForegroundColor Yellow
& (Join-Path $PSScriptRoot "stop-054.ps1")
Start-Sleep -Milliseconds 600

Write-Host "正在清理测试脏数据与旧 Whoosh 索引..." -ForegroundColor Yellow
Remove-Item -LiteralPath (Join-Path $StorageDir "litreview054.db") -Force -ErrorAction SilentlyContinue
Remove-Item -LiteralPath (Join-Path $StorageDir "litreview054.db-shm") -Force -ErrorAction SilentlyContinue
Remove-Item -LiteralPath (Join-Path $StorageDir "litreview054.db-wal") -Force -ErrorAction SilentlyContinue
Remove-Item -LiteralPath (Join-Path $StorageDir "whoosh_index") -Recurse -Force -ErrorAction SilentlyContinue
Remove-Item -LiteralPath (Join-Path $StorageDir "uploads") -Recurse -Force -ErrorAction SilentlyContinue

Write-Host "正在从 paper/ 目录重新导入 25 篇真实 PDF 论文、26 条可核验引文与初始 Whoosh 索引..." -ForegroundColor Cyan
Push-Location (Join-Path $RepoRoot "litreview")
& $BackendPython -c "from app.database import init_db, SessionLocal; from app.seed import seed_initial_data; init_db(); db=SessionLocal(); seed_initial_data(db); db.close(); print('25 篇真实论文库已重置并完成索引构建！')"
Pop-Location

Write-Host "提示：现在可双击 start-054.bat 启动干净的答辩演示环境。" -ForegroundColor Green
