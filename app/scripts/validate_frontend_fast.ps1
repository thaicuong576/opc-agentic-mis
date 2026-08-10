param(
    [switch]$Full
)

$ErrorActionPreference = "Stop"
$repoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
$python = Join-Path $repoRoot "app\.venv\Scripts\python.exe"

if (-not (Test-Path -LiteralPath $python)) {
    throw "Không tìm thấy Python của app tại $python"
}

$javascriptFiles = @(
    "app\frontend\app\app.js",
    "app\frontend\app\room-context.js",
    "app\frontend\app\controllers\input-controller.js",
    "app\frontend\app\controllers\sidebar-controller.js",
    "app\frontend\rooms\input-data-room.js",
    "app\frontend\rooms\overview-room.js",
    "app\frontend\rooms\agent-workflow-console.js"
)

Push-Location $repoRoot
try {
    Write-Host "[1/2] Kiểm tra cú pháp frontend..."
    foreach ($file in $javascriptFiles) {
        & node --check $file
        if ($LASTEXITCODE -ne 0) { throw "Node syntax check thất bại: $file" }
    }

    Write-Host "[2/2] Chạy test frontend tập trung..."
    if ($Full) {
        Push-Location (Join-Path $repoRoot "app")
        try {
            & $python -m pytest -q "tests"
        } finally {
            Pop-Location
        }
    } else {
        $testTargets = @(
            "app\tests\test_input_data_room.py",
            "app\tests\test_agent_workflow_console_spec.py",
            "app\tests\test_founder_overview_room.py",
            "app\tests\test_founder_decision_workspace.py"
        )
        & $python -m pytest -q @testTargets
    }
    if ($LASTEXITCODE -ne 0) { throw "Pytest thất bại." }

    Write-Host "Frontend validation hoàn tất."
} finally {
    Pop-Location
}
