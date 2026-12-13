param(
    [ValidatePattern('^[A-Za-z0-9][A-Za-z0-9_-]*$')]
    [string]$JobName = 'thesis',
    [string]$ManuscriptDirectory,
    [string]$OutputPdf
)

$ErrorActionPreference = 'Stop'
Get-Command xelatex, biber -ErrorAction Stop | Out-Null

$root = (Get-Item (Join-Path $PSScriptRoot '..\..')).FullName
$paths = Get-Content -LiteralPath (Join-Path $root 'project-paths.json') -Raw -Encoding UTF8 | ConvertFrom-Json
if ($ManuscriptDirectory) {
    $manuscript = (Resolve-Path -LiteralPath $ManuscriptDirectory).Path
} else {
    $manuscript = [IO.Path]::Combine($root, $paths.manuscript)
}
if ($OutputPdf) {
    $OutputPdf = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($OutputPdf)
}
Push-Location -LiteralPath $manuscript
try {
    $buildDir = Join-Path '.build' $JobName
    New-Item -ItemType Directory -Force -Path (Join-Path $buildDir 'chapters') | Out-Null
    $log = Join-Path $buildDir "$JobName.log"
    $texArgs = @('-no-shell-escape', '-interaction=nonstopmode', '-halt-on-error', '-file-line-error', "-output-directory=$buildDir", "-jobname=$JobName", 'main.tex')

    & xelatex @texArgs
    if ($LASTEXITCODE -ne 0) { throw "XeLaTeX failed. See $log." }

    $bbl = Join-Path $buildDir "$JobName.bbl"
    for ($cycle = 1; $cycle -le 2; $cycle++) {
        $previous = if (Test-Path -LiteralPath $bbl) { (Get-FileHash -LiteralPath $bbl).Hash }
        & biber "--input-directory=$buildDir" "--output-directory=$buildDir" $JobName
        if ($LASTEXITCODE -ne 0) { throw "Biber failed. See the .blg file in $buildDir." }
        # BibLaTeX 3.19 cannot distinguish a byte-identical .bbl from a skipped rerun.
        if ($previous -and $previous -eq (Get-FileHash -LiteralPath $bbl).Hash) {
            [IO.File]::AppendAllText((Resolve-Path -LiteralPath $bbl).Path,
                "`n% Biber rerun completed.`n", [Text.Encoding]::ASCII)
        }

        for ($pass = 1; $pass -le 2; $pass++) {
            & xelatex @texArgs
            if ($LASTEXITCODE -ne 0) { throw "XeLaTeX failed. See $log." }
        }

        if (-not (Select-String -LiteralPath $log -SimpleMatch 'Please (re)run Biber' -Quiet)) {
            break
        }
    }

    if (Select-String -LiteralPath $log -SimpleMatch 'Please (re)run Biber', 'There were undefined references', 'Label(s) may have changed' -Quiet) {
        Write-Warning "The PDF was generated, but references need checking. See $log."
    }

    if (-not $OutputPdf) {
        $outputName = $JobName
        if ($JobName -eq 'thesis') {
            $outputName = (Get-Content -LiteralPath 'output-name.txt' -Encoding UTF8 -Raw).Trim()
        }
        $outputDir = [IO.Path]::Combine($root, $paths.output)
        $OutputPdf = Join-Path $outputDir "$outputName.pdf"
    }
    [IO.Directory]::CreateDirectory((Split-Path -Parent $OutputPdf)) | Out-Null
    Copy-Item -LiteralPath (Join-Path $buildDir "$JobName.pdf") -Destination $OutputPdf
    Write-Output $OutputPdf
}
finally {
    Pop-Location
}
