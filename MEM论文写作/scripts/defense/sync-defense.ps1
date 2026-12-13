$ErrorActionPreference = 'Stop'
$root = (Get-Item (Join-Path $PSScriptRoot '..\..')).FullName
$assets = Join-Path $root 'tmp'
$source = Join-Path $root 'archive/previous-files/defense/MEM-Defense-Shenzhen-Main-Case-20261202.pptx'
$target = Join-Path $root 'MEM-Defense-Shenzhen-Audit-Revised-20261202-Date1127.pptx'
$spec = Get-Content (Join-Path $assets 'sync-defense.json') -Raw -Encoding UTF8 | ConvertFrom-Json
$power = New-Object -ComObject PowerPoint.Application
$deck = $null
function Update-Text($frame, $changes, $seen) {
    if (!$frame.HasText) { return }
    $range = $frame.TextRange
    foreach ($change in $changes) {
        if ($range.Text.Contains($change[0])) {
            $start = $range.Text.IndexOf($change[0], [StringComparison]::Ordinal) + 1
            $range.Characters($start, $change[0].Length).Text = $change[1]
            [void]$seen.Add($change[0])
        }
    }
}
try {
    if (Test-Path $target) { throw 'Revision already exists' }
    $deck = $power.Presentations.Open($source, -1, 0, 0)
    foreach ($item in $spec.PSObject.Properties) {
        $slide = $deck.Slides.Item([int]$item.Name)
        $seen = [Collections.Generic.HashSet[string]]::new()
        foreach ($shape in $slide.Shapes) {
            if ($shape.HasTextFrame) { Update-Text $shape.TextFrame $item.Value.text $seen }
            if ($shape.HasTable) {
                for ($row=1; $row -le $shape.Table.Rows.Count; $row++) {
                    for ($col=1; $col -le $shape.Table.Columns.Count; $col++) {
                        Update-Text ($shape.Table.Cell($row,$col).Shape.TextFrame) $item.Value.text $seen
                    }
                }
            }
        }
        foreach ($change in $item.Value.text) {
            if (!$seen.Contains($change[0])) { throw "Slide $($item.Name) text missing: $($change[0])" }
        }
        if ($item.Value.note) { $slide.NotesPage.Shapes.Placeholders.Item(2).TextFrame.TextRange.Text = $item.Value.note }
    }
    $deck.SaveCopyAs($target, 24)
    $deck.Close()
    $deck = $power.Presentations.Open($target, -1, 0, 0)
    if ($deck.Slides.Count -ne 22) { throw 'Expected 22 slides' }
    $render = Join-Path $assets 'defense-audit-preview'
    [void][IO.Directory]::CreateDirectory($render)
    $overflow = @()
    foreach ($slide in $deck.Slides) {
        if (!$slide.NotesPage.Shapes.Placeholders.Item(2).TextFrame.HasText) { throw "Missing notes on slide $($slide.SlideIndex)" }
        foreach ($shape in $slide.Shapes) {
            if ($shape.HasTextFrame -and $shape.TextFrame2.HasText) {
                $range = $shape.TextFrame2.TextRange
                if ($range.BoundHeight -gt ($shape.Height + 2) -or $range.BoundWidth -gt ($shape.Width + 2)) {
                    $overflow += "Slide $($slide.SlideIndex): $($range.Text)"
                }
            }
        }
        $slide.Export((Join-Path $render ('slide-{0:00}.png' -f $slide.SlideIndex)), 'PNG', 1280, 720)
    }
    if ($overflow.Count) { $overflow; throw 'Text exceeds shape bounds' }
    Write-Output "Verified 22 slides with notes: $target"
} finally {
    if ($deck) { $deck.Close() }
    if ($power.Presentations.Count -eq 0) { $power.Quit() }
}
