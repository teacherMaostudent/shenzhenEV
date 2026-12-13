$ErrorActionPreference='Stop'
$source=(Resolve-Path 'defense/答辩演讲稿-全论文讲解版.md').Path
$target=Join-Path (Split-Path $source) '答辩演讲稿-全论文讲解版.docx'
if (Test-Path -LiteralPath $target) { throw 'Word output already exists' }
$lines=[IO.File]::ReadAllLines($source)
$entries=[Collections.Generic.List[object]]::new()
$entries.Add(@{Style=-1; Text=$lines[0].Substring(2); Kind='Title'})
$entries.Add(@{Style=-1; Text=$lines[2].Replace('`',''); Kind='Intro'})
$entries.Add(@{Style=-1; Text=$lines[4].Replace('**',''); Kind='Time'})
$entries.Add(@{Style=-2; Text='主讲'; Kind='Section'})
$backup=$false
$slideCount=0
foreach ($line in $lines[5..($lines.Count-1)]) {
    if (!$line.Trim()) { continue }
    if ($line.StartsWith('## ')) {
        if (!$backup -and $line.Contains('问答备查')) {
            $entries.Add(@{Style=-2; Text='问答备查'; Kind='Backup'})
            $backup=$true
        }
        $slideCount++
        $entries.Add(@{Style=-3; Text=$line.Substring(3); Kind='Slide'})
    } else {
        $entries.Add(@{Style=-1; Text=$line; Kind='Speech'})
    }
}
if ($slideCount -ne 45 -or !$backup) { throw 'Source does not match the current 45-slide deck' }
$word=New-Object -ComObject Word.Application
$word.Visible=$false
$doc=$null
try {
    $doc=$word.Documents.Add()
    $doc.PageSetup.PaperSize=7
    $doc.PageSetup.TopMargin=56.7
    $doc.PageSetup.BottomMargin=56.7
    $doc.PageSetup.LeftMargin=62.4
    $doc.PageSetup.RightMargin=62.4
    $normal=$doc.Styles.Item(-1)
    $normal.Font.Name='Calibri'
    $normal.Font.NameFarEast='宋体'
    $normal.Font.Size=12
    $normal.ParagraphFormat.LineSpacingRule=5
    $normal.ParagraphFormat.LineSpacing=17.5
    $normal.ParagraphFormat.SpaceAfter=9
    $normal.ParagraphFormat.WidowControl=-1
    $green=2311723
    foreach ($index in @(-2,-3)) {
        $style=$doc.Styles.Item($index)
        $style.Font.Name='Calibri'
        $style.Font.NameFarEast='微软雅黑'
        $style.Font.Color=$green
        $style.Font.Bold=-1
        $style.ParagraphFormat.KeepWithNext=-1
        $style.ParagraphFormat.KeepTogether=-1
        $style.ParagraphFormat.SpaceAfter=5
        $style.ParagraphFormat.SpaceBefore=9
    }
    $headOne=$doc.Styles.Item(-2)
    $headOne.Font.Size=18
    $headTwo=$doc.Styles.Item(-3)
    $headTwo.Font.Size=13
    $headTwo.ParagraphFormat.LineSpacingRule=0
    $doc.Content.Text=($entries | ForEach-Object {$_.Text}) -join "`r"
    for ($i=0;$i -lt $entries.Count;$i++) {
        $entry=$entries[$i]
        $paragraph=$doc.Paragraphs.Item($i+1)
        $paragraph.Range.Style=$doc.Styles.Item($entry.Style)
        switch ($entry.Kind) {
            'Title' {
                $paragraph.Range.Font.NameFarEast='微软雅黑'
                $paragraph.Range.Font.Size=24
                $paragraph.Range.Font.Bold=-1
                $paragraph.Range.Font.Color=$green
                $paragraph.Format.SpaceAfter=14
                $paragraph.Format.LineSpacingRule=0
                $paragraph.Format.KeepWithNext=-1
            }
            'Intro' { $paragraph.Range.Font.Size=11; $paragraph.Format.KeepWithNext=-1 }
            'Time' { $paragraph.Range.Font.Bold=-1; $paragraph.Format.KeepWithNext=-1 }
            'Backup' { $paragraph.Format.PageBreakBefore=-1 }
            'Speech' { $paragraph.Format.KeepTogether=-1 }
        }
    }
    $footer=$doc.Sections.Item(1).Footers.Item(1)
    $footer.Range.Font.Size=9
    [void]$footer.PageNumbers.Add(1)
    $doc.Repaginate()
    $pages=$doc.ComputeStatistics(2)
    $doc.SaveAs2($target,16)
    $doc.Close(0)
    $doc=$null
    $doc=$word.Documents.Open($target,$false,$true)
    if ($doc.Paragraphs.Count -ne $entries.Count) { throw 'Paragraph count mismatch after reopening' }
    for ($i=0;$i -lt $entries.Count;$i++) {
        if ($doc.Paragraphs.Item($i+1).Range.Text.TrimEnd("`r") -cne $entries[$i].Text) { throw "Content mismatch at paragraph $($i+1)" }
    }
    "Created $slideCount slide notes in $pages Word pages and verified all paragraphs"
} finally {
    if ($null -ne $doc) { $doc.Close(0) }
    $word.Quit(0)
}
