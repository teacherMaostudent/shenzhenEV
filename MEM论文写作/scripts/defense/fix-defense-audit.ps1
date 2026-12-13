$ErrorActionPreference = 'Stop'
$root = (Get-Item (Join-Path $PSScriptRoot '..\..')).FullName
$assets = Join-Path $root 'tmp'
$base = Join-Path $root 'archive/previous-files/defense/MEM-Defense-Shenzhen-Modeling-Evolution-20261203.pptx'
$out = Join-Path $root 'MEM-Defense-Shenzhen-Defense-Checked-20261203.pptx'
$qa = Join-Path $assets 'defense-checked-preview'
[void][IO.Directory]::CreateDirectory($qa)
$updates = Get-Content (Join-Path $assets 'fix-defense-audit.json') -Raw -Encoding UTF8 | ConvertFrom-Json
$power = New-Object -ComObject PowerPoint.Application
$deck = $null
function Change-Text($slide, $old, $replacement) {
    foreach ($sh in $slide.Shapes) {
        if (!$sh.HasTextFrame -or !$sh.TextFrame.HasText) { continue }
        $r = $sh.TextFrame.TextRange
        $start = $r.Text.IndexOf($old,[StringComparison]::Ordinal)
        if ($start -ge 0) { $r.Characters($start+1,$old.Length).Text = $replacement; return }
    }
    throw "Text not found on slide $($slide.SlideIndex): $old"
}
try {
    if (Test-Path $out) { throw 'Target exists' }
    $deck = $power.Presentations.Open($base,-1,0,0)
    $fixed = 0
    $slide19 = $deck.Slides.Item(19)
    foreach ($sh in $slide19.Shapes) {
        if ($sh.HasTextFrame -and $sh.TextFrame.HasText -and $sh.TextFrame.TextRange.Text.Trim() -eq '25') {
            $sh.TextFrame.TextRange.Text = '17'
            $fixed++
        }
    }
    if ($fixed -ne 3) { throw "Expected three erroneous cells; found $fixed" }
    foreach ($entry in $updates.PSObject.Properties) {
        $s = $deck.Slides.Item([int]$entry.Name)
        foreach ($pair in $entry.Value) { Change-Text $s $pair[0] $pair[1] }
    }
    $pageUpdates = 0
    foreach ($s in $deck.Slides) {
        foreach ($sh in $s.Shapes) {
            if (!$sh.HasTextFrame -or !$sh.TextFrame.HasText) { continue }
            $r = $sh.TextFrame.TextRange
            if ($sh.Left -gt 830 -and $sh.Top -gt 490 -and $r.Text.Trim() -match '^\d{2}$') {
                $r.Text = '{0:00}' -f $s.SlideIndex
                $pageUpdates++
            }
            $r2 = $sh.TextFrame2.TextRange
            if ($r2.BoundWidth -gt ($sh.Width+2) -or $r2.BoundHeight -gt ($sh.Height+2)) { throw "Overflow slide $($s.SlideIndex): $($r.Text)" }
        }
        if (!$s.NotesPage.Shapes.Placeholders.Item(2).TextFrame.HasText) { throw "Missing notes on slide $($s.SlideIndex)" }
        $s.Export((Join-Path $qa ('slide-{0:00}.png' -f $s.SlideIndex)), 'PNG', 1280,720)
    }
    if ($deck.Slides.Count -ne 31 -or $pageUpdates -ne 24) { throw "Unexpected slide or footer count: $($deck.Slides.Count), $pageUpdates" }
    $deck.SaveCopyAs($out,24)
    Write-Output 'Verified 31 slides, 24 numbered footers and all speaker notes.'
} finally {
    if ($deck) { $deck.Close() }
    if ($power.Presentations.Count -eq 0) { $power.Quit() }
}
