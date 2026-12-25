# Renders each <name>.html in this folder to ..\<name>.png with Edge headless at 2x (918 CSS px -> 1836 px wide).
# Usage: render.ps1 "<name> <height> [<width>]" ...   (the lines figures.py and erd.py print; width defaults to 918).
# Called through powershell.exe -File it takes only the first name: call it once per figure then.
param([string[]]$specs)
$edge = @("C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe", "C:\Program Files\Microsoft\Edge\Application\msedge.exe") |
    Where-Object { Test-Path $_ } | Select-Object -First 1
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$profile = Join-Path $env:TEMP "mv_edge_render"
foreach ($spec in $specs) {
    $name, $h, $w = $spec -split ' '
    if (-not $w) { $w = 918 }
    $html = (Join-Path $here "$name.html") -replace '\\', '/'
    $out = Join-Path (Split-Path -Parent $here) "$name.png"
    & $edge --headless=new --disable-gpu --hide-scrollbars --no-first-run --user-data-dir="$profile" `
        --force-device-scale-factor=2 --window-size="$w,$h" --screenshot="$out" "file:///$html" 2>$null | Out-Null
    Start-Sleep -Milliseconds 300
    if (Test-Path $out) { "{0}: {1} bytes" -f $name, (Get-Item $out).Length } else { "{0}: NOT RENDERED" -f $name }
}
