param(
  [switch]$RequireZotero,
  [switch]$SkipPdf
)

$ErrorActionPreference = "Stop"
$Root = (Get-Item (Join-Path $PSScriptRoot '..\..')).FullName
Set-Location $Root

function Write-Step {
  param([string]$Message)
  Write-Host ""
  Write-Host "==> $Message" -ForegroundColor Cyan
}

function Test-RequiredCommand {
  param([string]$Name)
  if (-not (Get-Command $Name -ErrorAction SilentlyContinue)) {
    throw "Required command was not found on PATH: $Name"
  }
}

function Test-ZoteroReachable {
  param([string]$BaseUrl)
  try {
    $ping = & curl.exe -s --max-time 5 "$BaseUrl/connector/ping"
    return ($LASTEXITCODE -eq 0 -and $ping -match "Zotero is running")
  } catch {
    return $false
  }
}

function Invoke-CurlJson {
  param([string]$Url)
  $response = & curl.exe -s $Url
  if ($LASTEXITCODE -ne 0) {
    throw "curl failed for $Url"
  }
  if ($response -match "Local API is not enabled") {
    throw "Zotero Local API is not enabled. Enable it in Zotero, or ask Codex to enable extensions.zotero.httpServer.localAPI.enabled."
  }
  return $response | ConvertFrom-Json
}

function Get-ChildCollectionKeys {
  param(
    [array]$Collections,
    [string]$ParentKey
  )
  $children = @($Collections | Where-Object { $_.data.parentCollection -eq $ParentKey })
  $keys = @()
  foreach ($child in $children) {
    $keys += $child.key
    $keys += Get-ChildCollectionKeys -Collections $Collections -ParentKey $child.key
  }
  return $keys
}

Write-Step "Reading config"
$configPath = Join-Path $Root "kb.config.json"
if (-not (Test-Path $configPath)) {
  throw "Missing kb.config.json"
}
$config = Get-Content -Raw -Encoding UTF8 $configPath | ConvertFrom-Json
$baseUrl = $config.zotero.localApiBaseUrl
$libraryId = [string]$config.zotero.libraryId
$collectionName = [string]$config.zotero.collectionName
$bibPath = Join-Path $Root ([string]$config.zotero.canonicalBibtexExport)

if (-not $baseUrl) { $baseUrl = "http://127.0.0.1:23119" }
if (-not $libraryId) { throw "Missing zotero.libraryId in kb.config.json" }
if (-not $collectionName) { throw "Missing zotero.collectionName in kb.config.json" }

Write-Step "Checking required commands"
Test-RequiredCommand "node"
Test-RequiredCommand "curl.exe"

Write-Step "Checking Zotero local API"
$zoteroOnline = Test-ZoteroReachable -BaseUrl $baseUrl
if (-not $zoteroOnline) {
  if ($RequireZotero) {
    throw "Zotero is not reachable at $baseUrl. Start Zotero and rerun this script, or rerun without -RequireZotero to compile from the existing BibTeX export."
  }
  Write-Host "Zotero is not reachable at $baseUrl." -ForegroundColor Yellow
  Write-Host "Continuing in offline mode with the existing BibTeX file: $($config.zotero.canonicalBibtexExport)" -ForegroundColor Yellow
}

if ($zoteroOnline) {
  Write-Step "Repairing top-level PDF attachments without parent items"
  node (Join-Path $PSScriptRoot "repair-zotero-pdf-parents.mjs") --apply
  if ($LASTEXITCODE -ne 0) {
    throw "repair-zotero-pdf-parents failed"
  }

  Write-Step "Finding Zotero collection: $collectionName"
  $collections = @(Invoke-CurlJson "$baseUrl/api/users/$libraryId/collections?limit=1000")
  $rootCollection = $collections | Where-Object { $_.data.name -eq $collectionName } | Select-Object -First 1
  if (-not $rootCollection) {
    throw "Collection '$collectionName' was not found in Zotero library $libraryId."
  }

  $collectionKeys = @($rootCollection.key)
  if ($config.zotero.includeChildCollections) {
    $collectionKeys += Get-ChildCollectionKeys -Collections $collections -ParentKey $rootCollection.key
  }

  Write-Step "Exporting BibTeX from Zotero collections"
  $parts = @()
  foreach ($key in $collectionKeys) {
    $url = "$baseUrl/api/users/$libraryId/collections/$key/items?format=bibtex&limit=1000"
    $bib = (& curl.exe -s $url) -join "`n"
    if ($LASTEXITCODE -ne 0) {
      throw "Failed to export collection $key"
    }
    if ($bib -and $bib.Trim().Length -gt 0) {
      $parts += $bib.Trim()
    }
  }

  $uniqueEntries = [ordered]@{}
  foreach ($part in $parts) {
    $entries = [regex]::Split($part, "(?m)(?=^@\w+\{)")
    foreach ($entry in $entries) {
      $trimmed = $entry.Trim()
      if (-not $trimmed) { continue }
      $match = [regex]::Match($trimmed, "^@\w+\{\s*([^,]+),")
      if ($match.Success) {
        $uniqueEntries[$match.Groups[1].Value] = $trimmed
      }
    }
  }

  New-Item -ItemType Directory -Force -Path (Split-Path -Parent $bibPath) | Out-Null
  $content = ($uniqueEntries.Values -join "`r`n`r`n") + "`r`n"
  Set-Content -Encoding UTF8 -LiteralPath $bibPath -Value $content
  Write-Host "Exported $($uniqueEntries.Count) unique BibTeX entries to $($config.zotero.canonicalBibtexExport)"
} elseif (-not (Test-Path -LiteralPath $bibPath)) {
  throw "Cannot continue offline because the BibTeX file does not exist: $bibPath"
}

Write-Step "Repairing BibTeX export encoding and PDF paths"
node (Join-Path $PSScriptRoot "repair-bibtex-export.mjs")
if ($LASTEXITCODE -ne 0) {
  throw "repair-bibtex-export failed"
}

Write-Step "Checking Zotero/BBT wiring"
if ($zoteroOnline) {
  node scripts/references/kb.mjs zotero-check
  if ($LASTEXITCODE -ne 0) {
    throw "zotero-check failed"
  }
} else {
  Write-Host "Skipped Zotero/BBT wiring check in offline mode." -ForegroundColor Yellow
}

Write-Step "Reporting language distribution"
$bibText = Get-Content -Raw -Encoding UTF8 -LiteralPath $bibPath
$entryMatches = [regex]::Matches($bibText, "(?ms)^@\w+\{\s*([^,]+),(.+?)(?=^@\w+\{|\z)")
$cnEntries = @()
$enEntries = @()
$unknownEntries = @()
$suspectChinese = @()
foreach ($entryMatch in $entryMatches) {
  $key = $entryMatch.Groups[1].Value.Trim()
  $body = $entryMatch.Groups[2].Value
  $languageMatch = [regex]::Match($body, "(?mi)^\s*language\s*=\s*\{([^}]*)\}")
  $titleMatch = [regex]::Match($body, "(?mi)^\s*title\s*=\s*\{([^}]*)\}")
  $authorMatch = [regex]::Match($body, "(?mi)^\s*author\s*=\s*\{([^}]*)\}")
  $language = if ($languageMatch.Success) { $languageMatch.Groups[1].Value.Trim().ToLowerInvariant() } else { "" }
  $title = if ($titleMatch.Success) { $titleMatch.Groups[1].Value.Trim() } else { "" }
  $author = if ($authorMatch.Success) { $authorMatch.Groups[1].Value.Trim() } else { "" }
  $hasHan = ($title -match "\p{IsCJKUnifiedIdeographs}") -or ($author -match "\p{IsCJKUnifiedIdeographs}")

  if ($language -in @("zh", "zh-cn", "cn", "chinese")) {
    $cnEntries += $key
  } elseif ($language -in @("en", "eng", "english")) {
    $enEntries += $key
  } else {
    $unknownEntries += $key
  }

  if ($hasHan -and $language -notin @("zh", "zh-cn", "cn", "chinese")) {
    $suspectChinese += $key
  }
}
Write-Host "BibTeX language tags: CN=$($cnEntries.Count), EN=$($enEntries.Count), Unknown=$($unknownEntries.Count)"
if ($suspectChinese.Count -gt 0) {
  Write-Host "Entries that contain Chinese characters but are not tagged zh:" -ForegroundColor Yellow
  $suspectChinese | Select-Object -First 30 | ForEach-Object { Write-Host "  - $_" -ForegroundColor Yellow }
}
if ($unknownEntries.Count -gt 0) {
  Write-Host "Entries without a recognized language tag:" -ForegroundColor Yellow
  $unknownEntries | Select-Object -First 30 | ForEach-Object { Write-Host "  - $_" -ForegroundColor Yellow }
}

Write-Step "Ingesting sources into wiki"
node scripts/references/kb.mjs ingest
if ($LASTEXITCODE -ne 0) {
  throw "ingest failed"
}

Write-Step "Linting wiki"
node scripts/references/kb.mjs lint
if ($LASTEXITCODE -ne 0) {
  throw "lint failed"
}

if ($SkipPdf) {
  Write-Step "Skipping PDF compilation"
} else {
  Write-Step "Compiling the official manuscript (wiki content is not written into it)"
  & (Join-Path $Root 'scripts/thesis/build-thesis.ps1') -JobName 'thesis-kb-preview'
}
Set-Location $Root

Write-Step "Done"
if ($zoteroOnline) {
  Write-Host "Knowledge base synced from Zotero." -ForegroundColor Green
} else {
  Write-Host "Knowledge base synced in offline mode from existing local files." -ForegroundColor Green
}
Write-Host "Next useful Codex prompt: 根据 Zotero 新增文献更新文献卡片、文献矩阵和文献综述" -ForegroundColor Green
