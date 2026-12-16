#Requires -Version 5.1
<#
    Starts every Companion service in its own window.

    Usage:  .\scripts\run_all.ps1
    Stop:   Ctrl+C in each service window (uvicorn shuts down cleanly),
            then close the window.
#>
$root = Split-Path -Parent $PSScriptRoot
Write-Host "Starting Companion services from $root"

# Prefer PowerShell 7 (pwsh) but fall back to Windows PowerShell 5.1 so the
# launcher works on machines that only ship powershell.exe.
$shell = (Get-Command pwsh -ErrorAction SilentlyContinue).Source
if (-not $shell) {
    $shell = (Get-Command powershell -ErrorAction SilentlyContinue).Source
}
if (-not $shell) {
    Write-Error "Neither pwsh nor powershell found on PATH; cannot open service windows."
    exit 1
}
Write-Host "  service shell: $shell"

function Start-ServiceWindow([string]$name, [string]$module) {
    Write-Host "  starting $name ..."
    Start-Process $shell -ArgumentList @(
        "-NoExit",
        "-Command",
        "Set-Location -LiteralPath '$root'; python -m $module"
    )
    # Stagger so ports settle before dependent services start.
    Start-Sleep -Seconds 2
}

# Model services first (TTS downloads/loads XTTS-v2 on first run — slow).
Start-ServiceWindow "stt"          "services.stt.service"
Start-ServiceWindow "llm"          "services.llm.service"
Start-ServiceWindow "tts"          "services.tts.service"
Start-ServiceWindow "orchestrator" "services.orchestrator.service"
# Wake word last: it grabs the microphone immediately.
Start-ServiceWindow "wake-word"    "services.wake_word.service"

Write-Host ""
Write-Host "All services launched. The TTS window loads XTTS-v2 and can take a"
Write-Host "while (first run downloads the model). Watch each window for its"
Write-Host "'loaded' message before saying the wake word."
