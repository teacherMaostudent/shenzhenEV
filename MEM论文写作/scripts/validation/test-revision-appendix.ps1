param(
  [Parameter(Mandatory = $true)][string]$Data,
  [Parameter(Mandatory = $true)][string]$Run
)

$ErrorActionPreference = 'Stop'
$root = (Get-Item (Join-Path $PSScriptRoot '../..')).FullName
Push-Location -LiteralPath $root
try {
  $python = Join-Path $root '.venv-spatial-validation/Scripts/python.exe'
  & $python -I scripts/forecasting/issue_phase_wma_forecast.py `
    --data $Data --neural-run experiments/direct-fusion-20261202 `
    --phase-run experiments/phase-wma-20261202 --out "$Run/forecast"
  if ($LASTEXITCODE -ne 0) { throw "Forecast failed with exit code $LASTEXITCODE." }

  & $python -I scripts/siting/rerun_phase_wma_siting.py `
    --source ../src --data $Data --archive ../outputs_full_system `
    --forecast "$Run/forecast" --out "$Run/planning"
  if ($LASTEXITCODE -ne 0) { throw "Siting failed with exit code $LASTEXITCODE." }
}
finally {
  Pop-Location
}
