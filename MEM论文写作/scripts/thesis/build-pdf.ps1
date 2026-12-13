param([string]$JobName)
$ErrorActionPreference = 'Stop'
$build = Join-Path $PSScriptRoot 'build-thesis.ps1'
if ($PSBoundParameters.ContainsKey('JobName')) {
    & $build -JobName $JobName
} else {
    & $build
}
