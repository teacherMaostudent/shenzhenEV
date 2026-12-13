param(
  [switch]$Apply,
  [switch]$AllowSelectedCollection,
  [int]$Limit = 0
)

$ErrorActionPreference = "Stop"
$argsForNode = @()
if ($Apply) { $argsForNode += "--apply" }
if ($AllowSelectedCollection) { $argsForNode += "--allow-selected-collection" }
if ($Limit -gt 0) { $argsForNode += @("--limit", [string]$Limit) }

node (Join-Path $PSScriptRoot "repair-zotero-pdf-parents.mjs") @argsForNode
exit $LASTEXITCODE
