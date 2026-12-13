# Add the existing per-user MiKTeX installation to this process only.
if (-not (Get-Command xelatex -ErrorAction SilentlyContinue)) {
  $texInstallCandidates = @()
  $texRegistry = Get-ItemProperty 'HKCU:\Software\MiKTeX.org\MiKTeX\2.9\Core' -ErrorAction SilentlyContinue
  if ($texRegistry.UserInstall) {
    $texInstallCandidates += Join-Path $texRegistry.UserInstall 'miktex\bin\x64'
  }
  $texInstallCandidates += Join-Path $env:LOCALAPPDATA 'Programs\MiKTeX\miktex\bin\x64'
  foreach ($texCandidate in ($texInstallCandidates | Select-Object -Unique)) {
    if (Test-Path -LiteralPath (Join-Path $texCandidate 'xelatex.exe')) {
      $env:PATH = "$texCandidate;$env:PATH"
      break
    }
  }
}
