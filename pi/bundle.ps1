# Build deploy zip from Windows for copying to Raspberry Pi.
$Root = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
if (-not (Test-Path "$Root\protocol.py")) {
    $Root = Split-Path -Parent $PSScriptRoot
}
$Out = Join-Path $Root "rc-audio-pi-bundle.zip"
$Staging = Join-Path $env:TEMP "rc-audio-pi-bundle"

Remove-Item -Recurse -Force $Staging -ErrorAction SilentlyContinue
New-Item -ItemType Directory -Path "$Staging\pi" | Out-Null

Copy-Item "$Root\protocol.py" $Staging
Copy-Item "$Root\rc_rx_ardupilot.py" $Staging
Copy-Item "$Root\requirements-pi.txt" $Staging
Copy-Item "$Root\pi\config.example.json" "$Staging\pi\"
Copy-Item "$Root\pi\install.sh" "$Staging\pi\"
Copy-Item "$Root\pi\rc-audio-rx.service" "$Staging\pi\"
Copy-Item "$Root\pi\README.md" "$Staging\pi\"

Compress-Archive -Path "$Staging\*" -DestinationPath $Out -Force
Remove-Item -Recurse -Force $Staging

Write-Host "Created $Out"
Write-Host "Copy to Pi:  scp rc-audio-pi-bundle.zip pi@<pi-ip>:~"
Write-Host "On Pi:       unzip rc-audio-pi-bundle.zip && cd pi && sudo bash install.sh"
