$ErrorActionPreference = 'Stop'
$root = (Get-Item (Join-Path $PSScriptRoot '..\..')).FullName
$assets = Join-Path $root 'tmp'
$base = Join-Path $root 'archive/previous-files/defense/MEM-Defense-Shenzhen-Audit-Revised-20261202-Date1127.pptx'
$out = Join-Path $root 'MEM-Defense-Shenzhen-Modeling-Evolution-20261203.pptx'
$spec = Get-Content (Join-Path $assets 'defense-evolution.json') -Encoding UTF8 -Raw | ConvertFrom-Json
$power = New-Object -ComObject PowerPoint.Application
$deck = $null
function Color($r,$g,$b) { $r + 256*$g + 65536*$b }
$green = Color 45 69 40
$ink = Color 37 47 39
$accent = Color 70 105 55
$mist = Color 241 245 238
function Label($slide,$x,$y,$w,$h,$text,$size,$shade,$bold=0) {
    $sh = $slide.Shapes.AddTextbox(1,$x,$y,$w,$h)
    $frame = $sh.TextFrame2
    $frame.MarginLeft = 0; $frame.MarginRight = 0; $frame.MarginTop = 0; $frame.MarginBottom = 0
    $frame.AutoSize = 0
    $range = $frame.TextRange
    $range.Text = $text
    $range.Font.Name = 'Microsoft YaHei'
    $range.Font.NameFarEast = 'Microsoft YaHei'
    $range.Font.Size = $size
    $sh.TextFrame.TextRange.Font.Bold = [int]$bold
    $range.Font.Fill.ForeColor.RGB = $shade
    $sh.Height = $h
    $sh
}
function Bar($slide,$x,$y,$w,$h,$shade) {
    $sh = $slide.Shapes.AddShape(1,$x,$y,$w,$h)
    $sh.Fill.ForeColor.RGB = $shade
    $sh.Line.Visible = 0
}
try {
    if (Test-Path $out) { throw 'Output already exists' }
    $deck = $power.Presentations.Open($base,-1,0,0)
    $original = @{}
    foreach ($s in $deck.Slides) { $original[$s.SlideIndex] = $s.SlideID }
    foreach ($item in $spec) {
        $prev = $deck.Slides.FindBySlideID($original[[int]$item.after])
        $index = $prev.SlideIndex + 1
        while ($index -le $deck.Slides.Count -and $deck.Slides.Item($index).Name.StartsWith('ModelEvolution')) { $index++ }
        $s = $deck.Slides.Add($index,12)
        $s.Name = 'ModelEvolution' + $s.SlideID
        $s.DisplayMasterShapes = 0
        $s.FollowMasterBackground = 0
        $s.Background.Fill.ForeColor.RGB = 16777215
        Bar $s 0 0 960 7 $accent
        $null = Label $s 56 28 840 24 $item.section 13 $accent -1
        $null = Label $s 56 56 848 64 $item.title 27 $green -1
        $null = Label $s 56 112 848 30 $item.sub 14 $ink
        $y = 157
        foreach ($row in $item.rows) {
            Bar $s 56 $y 848 46 $mist
            Bar $s 56 $y 3 46 $accent
            $null = Label $s 69 ($y+12) 188 28 $row[0] 15 $green -1
            $null = Label $s 259 ($y+12) 630 38 $row[1] 14 $ink
            $y += 52
        }
        $null = Label $s 56 505 820 20 $item.source 10 $accent
        $n = Label $s 888 505 25 20 '00' 10 $accent
        $n.Name = 'EvolutionPageNumber'
        $s.NotesPage.Shapes.Placeholders.Item(2).TextFrame.TextRange.Text = $item.note
    }
    $fast = $deck.Slides.FindBySlideID($original[14])
    $common = $deck.Slides.FindBySlideID($original[17]).SlideIndex
    foreach ($sh in $fast.Shapes) {
        if ($sh.HasTextFrame -and $sh.TextFrame.HasText) {
            $r = $sh.TextFrame.TextRange
            if ($r.Text.Contains('17')) { $r.Text = $r.Text.Replace('17', [string]$common) }
        }
    }
    $render = Join-Path $assets 'defense-evolution-preview'
    [void][IO.Directory]::CreateDirectory($render)
    $errors = @()
    foreach ($s in $deck.Slides) {
        $i = $s.SlideIndex
        foreach ($sh in $s.Shapes) {
            if ($sh.HasTextFrame -and $sh.TextFrame2.HasText) {
                $r = $sh.TextFrame2.TextRange
                if ($sh.Name -eq 'EvolutionPageNumber' -or ($sh.Left -gt 850 -and $sh.Top -gt 490 -and $r.Text -match '^\d{2}$')) { $r.Text = ('{0:00}' -f $i) }
                if ($r.BoundWidth -gt ($sh.Width+2) -or $r.BoundHeight -gt ($sh.Height+2)) { $errors += "$i $($r.Text) $($r.BoundWidth)/$($sh.Width) $($r.BoundHeight)/$($sh.Height)" }
            }
        }
        if (!$s.NotesPage.Shapes.Placeholders.Item(2).TextFrame.HasText) { throw "Missing speaker notes on $i" }
        $s.Export((Join-Path $render ('slide-{0:00}.png' -f $i)), 'PNG',1280,720)
    }
    if ($errors.Count) { throw ($errors -join "`n") }
    if ($deck.Slides.Count -ne (22+$spec.Count)) { throw 'Slide count mismatch' }
    $deck.SaveCopyAs($out,24)
    Write-Output "Validated $($deck.Slides.Count) slides with notes."
} finally {
    if ($deck) { $deck.Close() }
    if ($power.Presentations.Count -eq 0) { $power.Quit() }
}
