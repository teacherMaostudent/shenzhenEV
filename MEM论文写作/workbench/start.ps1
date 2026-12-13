param(
    [string]$Data,
    [string]$JavaHome = 'C:\Program Files\Java\jdk-17',
    [ValidatePattern('^[A-Za-z0-9_.-]+$')][string]$MySqlService = 'MySQL',
    [switch]$NoBrowser,
    [switch]$ResetPassword
)
$ErrorActionPreference = 'Stop'
$env:WORKBENCH_PROJECT = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..')).Path
$paths = Get-Content -LiteralPath (Join-Path $env:WORKBENCH_PROJECT 'project-paths.json') -Raw -Encoding UTF8 | ConvertFrom-Json
$logDirectory = [IO.Path]::Combine($env:WORKBENCH_PROJECT, $paths.workbenchLogs)
$null = [IO.Directory]::CreateDirectory($logDirectory)
$launchLog = Join-Path $logDirectory "startup-$(Get-Date -Format 'yyyyMMdd-HHmmss-fff')-$PID.log"
$null = Start-Transcript -LiteralPath $launchLog
Write-Host "启动日志 $launchLog"
$port = if ($env:WORKBENCH_PORT) { [int]$env:WORKBENCH_PORT } else { 8000 }
$url = "http://127.0.0.1:$port"
try { $catalog = Invoke-RestMethod "$url/api/tasks" -TimeoutSec 2 } catch { $catalog = $null }
if ($catalog.'graph-gru'.fields -and $catalog.publish.fields) {
    Write-Host "实验工作台已运行 $url"
    if (-not $NoBrowser) { Start-Process $url }
    exit 0
}

$java = Join-Path $JavaHome 'bin/java.exe'
if (-not (Test-Path -LiteralPath $java -PathType Leaf)) { throw '请指定 JDK 17 或更高版本的 -JavaHome。' }
$settings = Join-Path $env:LOCALAPPDATA 'MEM-Experiment-Workbench'
$dataFile = Join-Path $settings 'data-path.txt'
if (-not $Data) { $Data = $env:WORKBENCH_DATA }
if (-not $Data -and (Test-Path -LiteralPath $dataFile)) {
    $savedData = Get-Content -LiteralPath $dataFile -Raw -Encoding UTF8
    if ($savedData -and (Test-Path -LiteralPath (Join-Path $savedData 'charge_1hour/volume.csv') -PathType Leaf)) {
        $Data = $savedData
    }
}
if (-not $Data) { $Data = (Read-Host '请输入 UrbanEV 分区数据目录').Trim('"') }
if (-not $Data -or -not (Test-Path -LiteralPath (Join-Path $Data 'charge_1hour/volume.csv') -PathType Leaf)) { throw '未找到 charge_1hour/volume.csv。' }
$env:WORKBENCH_DATA = (Resolve-Path -LiteralPath $Data).Path
$env:JAVA_HOME = $JavaHome
$env:WORKBENCH_SPARK_JAVA_HOME = $JavaHome
$null = [IO.Directory]::CreateDirectory($settings)
[IO.File]::WriteAllText($dataFile, $env:WORKBENCH_DATA)

if (-not $env:WORKBENCH_DB_URL) {
    $service = Get-Service -Name $MySqlService
    if ($service.Status -eq 'Stopped') {
        Write-Host "正在启动 MySQL 服务 $MySqlService"
        try { Start-Service -Name $MySqlService }
        catch {
            $elevated = Start-Process powershell.exe -Verb RunAs -Wait -PassThru -ArgumentList @(
                '-NoProfile', '-NonInteractive', '-Command',
                "`$ErrorActionPreference='Stop'; Start-Service -Name '$MySqlService'"
            )
            if ($elevated.ExitCode -ne 0) { throw "无法启动 MySQL 服务 $MySqlService。" }
        }
    }
    $service.WaitForStatus('Running', [TimeSpan]::FromSeconds(30))
}
Push-Location -LiteralPath $PSScriptRoot
try {
    & npm.cmd ci --ignore-scripts --no-audit --no-fund | Out-Host
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    & npm.cmd run build | Out-Host
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    & mvn.cmd -B -DskipTests package | Out-Host
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    $credentialFile = Join-Path $settings 'mysql-password.dpapi'
    $localAccount = -not $env:WORKBENCH_DB_URL -and (-not $env:WORKBENCH_DB_USER -or $env:WORKBENCH_DB_USER -eq 'root')
    $usePrompt = $ResetPassword -or -not (Test-Path -LiteralPath $credentialFile) -or -not $localAccount
    $secret = $null
    $hasPassword = Test-Path Env:WORKBENCH_DB_PASSWORD
    if (-not $hasPassword) {
        if (-not $usePrompt) {
            try { $secret = Get-Content -LiteralPath $credentialFile -Raw | ConvertTo-SecureString }
            catch { Write-Warning '无法读取已保存的密码，请重新输入。' }
        }
        if ($null -eq $secret) {
            $secret = Read-Host '请输入 MySQL 密码' -AsSecureString
            if ($localAccount -and $secret.Length -gt 0 -and (Read-Host '为当前 Windows 用户加密保存密码以便下次直接启动？[y/N]') -eq 'y') {
                [IO.File]::WriteAllText($credentialFile, (ConvertFrom-SecureString -SecureString $secret))
            }
        }
    }

    $browserJob = $null
    try {
        if (-not $NoBrowser) {
            $browserJob = Start-Job -ArgumentList $url -ScriptBlock {
                param($Url)
                $deadline = (Get-Date).AddMinutes(2)
                while ((Get-Date) -lt $deadline) {
                    try {
                        $tasks = Invoke-RestMethod "$Url/api/tasks" -TimeoutSec 2 -ErrorAction Stop
                        if ($tasks.'graph-gru'.fields -and $tasks.publish.fields) {
                            Start-Process $Url
                            break
                        }
                    } catch { }
                    Start-Sleep -Seconds 1
                }
            }
        }
        if ($null -ne $secret) {
            $ptr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secret)
            try { $env:WORKBENCH_DB_PASSWORD = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($ptr) }
            finally { [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($ptr) }
        }
        Write-Host "实验工作台地址 $url"
        & $java -jar 'target/experiment-workbench-0.1.0.jar' | Out-Host
        exit $LASTEXITCODE
    } finally {
        if ($browserJob) { Remove-Job -Job $browserJob -Force }
        if ($null -ne $secret) { $secret.Dispose(); Remove-Item Env:WORKBENCH_DB_PASSWORD -ErrorAction SilentlyContinue }
    }
} finally { Pop-Location }
