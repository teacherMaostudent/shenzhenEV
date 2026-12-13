param(
    [switch]$Finalize,
    [string]$OutputPath = (Join-Path $PSScriptRoot '../../../MEM-Defense.pptx')
)
$ErrorActionPreference = 'Stop'
$power = New-Object -ComObject PowerPoint.Application
$deck = $null
try {
    $assets = Join-Path $PSScriptRoot '../../../tmp/ppt-shenzhen-main-case'
    $draft = Join-Path $assets 'defense-draft.pptx'
    $deck = $power.Presentations.Open($draft, -1, 0, 0)
    $notes = Get-Content (Join-Path $assets 'speaker-notes.json') -Raw -Encoding UTF8 | ConvertFrom-Json
    if ($notes.Count -ne $deck.Slides.Count) { throw "Wrong slide count: $($notes.Count) notes, $($deck.Slides.Count) slides" }
    $render = Join-Path $assets 'ppt-review'
    [void][IO.Directory]::CreateDirectory($render)
    $overflow = @()
    for ($i = 1; $i -le $deck.Slides.Count; $i++) {
        $slide = $deck.Slides.Item($i)
        $slide.Export((Join-Path $render ('slide-{0:00}.png' -f $i)), 'PNG', 1280, 720)
        foreach ($shape in $slide.Shapes) {
            if ($shape.HasTextFrame -and $shape.TextFrame2.HasText -and $shape.Name -like 'Text or shape *') {
                $range = $shape.TextFrame2.TextRange
                if ($range.BoundHeight -gt ($shape.Height + 2) -or $range.BoundWidth -gt ($shape.Width + 2)) {
                    $overflow += "Slide $i - $($range.Text) [bounds $($range.BoundHeight) x $($range.BoundWidth); frame $($shape.Height) x $($shape.Width)]"
                }
            }
        }
        if ($Finalize) {
            $noteBox = $slide.NotesPage.Shapes.Placeholders.Item(2)
            $noteBox.TextFrame.TextRange.Text = [string]$notes[$i-1]
        }
    }
    $overflow | Set-Content (Join-Path $render 'overflow.txt') -Encoding UTF8
    if ($overflow.Count -gt 0) { $overflow | Write-Output; throw 'Text overflow detected' }
    if ($Finalize) {
        $target = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($OutputPath)
        if (Test-Path -LiteralPath $target) { throw "Refusing to overwrite $target" }
        $deck.SaveAs($target, 24)
        Write-Output "Saved $target"
    }
    Write-Output "Validated $($deck.Slides.Count) slides"
} finally {
    if ($null -ne $deck) { $deck.Saved = -1; $deck.Close() }
}
