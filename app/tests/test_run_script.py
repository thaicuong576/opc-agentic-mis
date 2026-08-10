from pathlib import Path


def test_run_script_isolates_process_ownership_by_worktree_and_port():
    app_root = Path(__file__).resolve().parents[1]
    wrapper = (app_root / "run.ps1").read_text(encoding="utf-8")
    script = (app_root / "scripts" / "run.ps1").read_text(encoding="utf-8")

    assert 'scripts\\run.ps1' in wrapper
    assert "& $CanonicalLauncher @args" in wrapper
    assert "$RepositoryRoot = Split-Path -Parent $AppRoot" in script
    assert 'Join-Path $RepositoryRoot ".venv\\Scripts\\python.exe"' in script

    assert "Test-DemoHealth" in script
    assert "Get-NetTCPConnection" in script
    assert "Invoke-RestMethod -Uri $HealthUrl" in script
    assert 'runtime"' in script
    assert '"pids"' in script
    assert '"demo-$Port.json"' in script
    assert "[int]$Listener.OwningProcess -ne $OwnedProcessId" in script
    assert "[string]$metadata.app_root -ne $AppRoot" in script
    assert "$ListenerProcessId = [int]$activeListener.OwningProcess" in script
    assert "[int]$listenerProcess.ParentProcessId -ne $server.Id" in script
    assert "process_id = $ListenerProcessId" in script
    assert "launcher_process_id = $server.Id" in script
    assert '"Port $Port is owned by another process or worktree. No process was stopped."' in script
    assert "Stop-StaleDemoServers" not in script
    assert "Get-CimInstance Win32_Process |" not in script
    assert "--reload" not in script
    assert "Start-Sleep -Seconds 2" not in script


def test_run_script_accepts_explicit_runtime_configuration():
    app_root = Path(__file__).resolve().parents[1]
    script = (app_root / "scripts" / "run.ps1").read_text(encoding="utf-8")

    for parameter in ["$Port", "$EnvFile", "$RuntimeDb", "$DocumentStorage", "$Restart", "$NoBrowser"]:
        assert parameter in script
    assert "$env:OPC_RUNTIME_DB_PATH" in script
    assert "$env:OPC_DOCUMENT_STORAGE_PATH" in script
    assert '@("--env-file", $ResolvedEnvFile)' in script
