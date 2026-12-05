# Renders every slide of a .pptx to PNG with the installed PowerPoint (visual QA).
param([string]$Deck, [string]$OutDir)
$ppt = New-Object -ComObject PowerPoint.Application
try {
  $p = $ppt.Presentations.Open((Resolve-Path $Deck).Path, $true, $false, $false)
  New-Item -ItemType Directory -Force $OutDir | Out-Null
  Get-ChildItem $OutDir -Filter *.png | Remove-Item -Force
  $i = 1
  foreach ($s in $p.Slides) { $s.Export((Join-Path (Resolve-Path $OutDir).Path ("slide-{0:D2}.png" -f $i)), "PNG", 1600, 900); $i++ }
  $p.Close()
} finally { $ppt.Quit() }
