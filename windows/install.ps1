# One-line install for Windows (paste into PowerShell):
#   irm https://raw.githubusercontent.com/Katchaniii/larva-nociception-rig/main/windows/install.ps1 | iex
# Downloads the latest version and runs windows\setup.ps1. No admin rights needed.
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
$zip = Join-Path $env:TEMP 'larva-rig.zip'
$tmp = Join-Path $env:TEMP 'larva-rig-src'
Invoke-WebRequest 'https://codeload.github.com/Katchaniii/larva-nociception-rig/zip/refs/heads/main' -OutFile $zip
Remove-Item $tmp -Recurse -Force -ErrorAction SilentlyContinue
Expand-Archive $zip -DestinationPath $tmp -Force
$src = (Get-ChildItem $tmp -Directory | Select-Object -First 1).FullName
& powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $src 'windows\setup.ps1')
Remove-Item $zip, $tmp -Recurse -Force -ErrorAction SilentlyContinue
