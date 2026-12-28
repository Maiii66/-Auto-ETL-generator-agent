$Host.UI.RawUI.WindowTitle = "Auto ETL - Launcher"
Set-Location -LiteralPath (Split-Path -Parent $PSScriptRoot)

if (-not (Test-Path ".venv\Scripts\Activate.ps1")) {
    Write-Host "FAIL: .venv not found. Create it with: python -m venv .venv"
    exit 1
}

docker info *> $null
if ($LASTEXITCODE -ne 0) {
    Write-Host "FAIL: Docker Desktop is not running."
    exit 1
}

$image = docker image inspect etl-sandbox 2>$null
if ($LASTEXITCODE -ne 0) {
    Write-Host "Building etl-sandbox..."
    docker build -t etl-sandbox docker\sandbox
    if ($LASTEXITCODE -ne 0) { exit 1 }
}

& .\.venv\Scripts\python.exe scripts\preflight.py --no-llm
if ($LASTEXITCODE -ne 0) {
    Write-Host "FAIL: preflight checks did not pass; no services were started."
    exit 1
}

Start-Process powershell -ArgumentList '-NoExit', '-Command', '$Host.UI.RawUI.WindowTitle=''Auto ETL - Worker''; .\.venv\Scripts\Activate.ps1; python -m src.worker'
Start-Process powershell -ArgumentList '-NoExit', '-Command', '$Host.UI.RawUI.WindowTitle=''Auto ETL - Watchers''; .\.venv\Scripts\Activate.ps1; python -m src.watcher.run_watchers'
Start-Process powershell -ArgumentList '-NoExit', '-Command', '$Host.UI.RawUI.WindowTitle=''Auto ETL - UI''; .\.venv\Scripts\Activate.ps1; streamlit run src\ui\app.py'

Write-Host "Open the UI at http://localhost:8501"
