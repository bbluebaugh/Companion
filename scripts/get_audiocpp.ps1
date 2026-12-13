<#
.SYNOPSIS
  Download prebuilt audio.cpp binaries (issue #2 TTS backend).
.DESCRIPTION
  Fetches a GitHub release archive from https://github.com/0xShug0/audio.cpp
  and extracts it into a local folder, then prints the model-download and
  server-start steps. Model weights are NOT downloaded here (XTTS v2 weights
  are under the Coqui Public Model License and must be accepted on Hugging
  Face).
.PARAMETER Version
  audio.cpp release tag, e.g. v0.9.8.
.PARAMETER Asset
  Asset suffix, e.g. windows-x64-vulkan-portable, windows-x64-cuda12.4,
  windows-x64-cpu. List all: https://github.com/0xShug0/audio.cpp/releases
.PARAMETER Dest
  Destination directory for the extracted binaries.
.EXAMPLE
  .\scripts\get_audiocpp.ps1
  .\scripts\get_audiocpp.ps1 -Asset windows-x64-cuda12.4
#>
param(
    [string]$Version = "v0.9.8",
    [string]$Asset = "windows-x64-vulkan-portable",
    [string]$Dest = "$PSScriptRoot\..\audio_cpp"
)
$ErrorActionPreference = "Stop"

$zipName = "audio-$Version-bin-$Asset.zip"
$url = "https://github.com/0xShug0/audio.cpp/releases/download/$Version/$zipName"
$Dest = (New-Item -ItemType Directory -Force $Dest).FullName
$zipPath = Join-Path $Dest $zipName

Write-Host "Downloading $url"
Write-Host "  -> $zipPath (50-500 MB, please be patient)"
Invoke-WebRequest -Uri $url -OutFile $zipPath

Write-Host "Extracting to $Dest"
Expand-Archive -Path $zipPath -DestinationPath $Dest -Force
Remove-Item $zipPath

Write-Host @"

Done. Next steps:
  1. Download XTTS v2 GGUF weights (CPML license, accept on Hugging Face):
       https://huggingface.co/onicubag/xTTSv2-GGUF
     Put a Q8_0 package (one GPT gguf + xtts-v2-vocoder-f16.gguf) in
       $Dest\models\XTTS-v2-Q8
  2. Copy scripts\audiocpp_server.example.json next to the binaries and
     adjust 'path' / 'backend' if needed.
  3. Start the server:
       .\audiocpp_server.exe --config audiocpp_server.json
     Check http://127.0.0.1:8080/health
  4. Set in .env:  TTS_ENGINE=audiocpp
     Then run scripts\tts_bench.py to benchmark against the Coqui backend.
"@
