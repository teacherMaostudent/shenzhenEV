$ErrorActionPreference = 'Stop'
$controls = @('--launcher-help', '--launcher-plan', '--launcher-no-pause', '--launcher-yes')
$unknown = @($args | Where-Object { $_ -like '--launcher-*' -and $_ -notin $controls })
$plan = '--launcher-plan' -in $args
$help = '--launcher-help' -in $args
$noPause = $plan -or '--launcher-no-pause' -in $args
$yes = '--launcher-yes' -in $args
$arguments = @($args | Where-Object { $_ -notin $controls })

# 支持以空格分隔的参数及成对的单/双引号；只拆分字符串，不执行用户输入的代码。
function Split-ArgumentLine([string]$Line) {
    $Line = $Line.Trim()
    $pattern = '\G(?:"([^"\r\n]*)"|''([^''\r\n]*)''|([^\s"'']+))(?:\s+|$)'
    $position = 0
    foreach ($match in [regex]::Matches($Line, $pattern)) {
        $position += $match.Length
        foreach ($i in 1..3) {
            if ($match.Groups[$i].Success) { $match.Groups[$i].Value; break }
        }
    }
    if ($position -ne $Line.Length) { throw '参数引号不匹配。请使用 --选项 "含空格的值" 的格式。' }
}

# 用 Windows 原生命令行的转义规则传参，保留引号、空串及带空格路径末尾的反斜杠。
function Quote-NativeArgument([string]$Value) {
    if ($Value -ne '' -and $Value -notmatch '[\s"]') { return $Value }
    return '"' + ($Value -replace '(\\*)"', '$1$1\"' -replace '(\\+)$', '$1$1') + '"'
}

function Invoke-Child([string]$Executable, [string[]]$Tokens, [string]$Directory) {
    $command = [Diagnostics.ProcessStartInfo]::new()
    $command.FileName = $Executable
    $command.Arguments = ($Tokens | ForEach-Object { Quote-NativeArgument $_ }) -join ' '
    $command.WorkingDirectory = $Directory
    $command.UseShellExecute = $false
    $process = [Diagnostics.Process]::Start($command)
    try { $process.WaitForExit(); return $process.ExitCode }
    finally { $process.Dispose() }
}

try {
    if ($unknown.Count) { throw "未知的启动器选项：$($unknown -join ', ')" }
    $key = $env:MEM_ONE_CLICK_SCRIPT
    if ($key -notmatch '^(?:[a-zA-Z0-9_-]+/)*[a-zA-Z0-9_-]+\.(py|ps1|mjs)$') { throw '脚本路径无效，请从对应的 .cmd 启动。' }
    $extension = $Matches[1]
    $root = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '../..')).Path
    $scriptPath = Join-Path $root "scripts/$key"
    if (-not (Test-Path -LiteralPath $scriptPath -PathType Leaf)) { throw "找不到脚本：$scriptPath" }
    $config = Get-Content -LiteralPath (Join-Path $PSScriptRoot 'profiles.json') -Raw -Encoding UTF8 | ConvertFrom-Json
    $settings = $config.profiles.PSObject.Properties[$key].Value
    $directory = if ($settings.directory) { Join-Path $root $settings.directory } else { $root }
    $library = $config.library.PSObject.Properties[$key].Value
    if (-not $library) { $library = $config.library.PSObject.Properties[(Split-Path -Leaf $key)].Value }
    $fields = @($settings.fields | Where-Object { $null -ne $_ })
    $outputField = $fields | Where-Object { $_ -like '!*' } | Select-Object -First 1
    $defaultArgs = @($settings.defaults | Where-Object { $null -ne $_ })
    $stem = [IO.Path]::GetFileNameWithoutExtension($key)
    $stamp = (Get-Date -Format 'yyyyMMdd-HHmmss-fff') + '-' + [guid]::NewGuid().ToString('N').Substring(0, 6)
    $newOutput = "tmp/one-click-runs/$stem-$stamp" + $settings.suffix
    $requiresInput = -not $arguments.Count -and ($fields.Count -or $settings.requiredArgs)
    if (-not $arguments.Count -and -not $requiresInput) {
        $arguments = @($defaultArgs | ForEach-Object { if ($_ -eq '@job') { "OneClick-$stamp" } else { $_ } })
    }
    switch ($extension) {
        py {
            $exe = Join-Path $root '.venv-spatial-validation/Scripts/python.exe'
            $prefix = @('-I', '-X', 'utf8', $scriptPath)
        }
        ps1 {
            $exe = Join-Path $PSHOME 'powershell.exe'
            $prefix = @('-NoLogo', '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', $scriptPath)
        }
        mjs { $exe = 'node.exe'; $prefix = @($scriptPath) }
    }
    if ($plan) {
        [pscustomobject]@{
            target = "scripts/$key"; directory = $directory; executable = $exe
            arguments = @($prefix + $arguments); requiredPrompts = @($fields)
            interactive = [bool]$requiresInput; library = [bool]$library
        } | ConvertTo-Json -Depth 4 -Compress
        exit 0
    }
    Write-Host "`nscripts/$key"
    if ($library) { Write-Host $library; exit 0 }
    if ($settings.note) { Write-Host $settings.note }
    if ($key -like 'thesis/revisions/*') {
        Write-Warning '这是一次性修订脚本，可能改写论文源文件。请先备份，并核对所需的历史快照。'
    }
    if ($help) {
        if ($fields.Count) { Write-Host ('依次填写：' + ($fields -join ' → ') + '（! 表示新的输出路径）') }
        Write-Host '双击可交互运行。终端可传原脚本参数；--launcher-plan 仅预览，--launcher-no-pause 不交互，--launcher-yes 确认执行会写入的任务。'
        exit 0
    }
    if ($requiresInput) {
        if ($noPause) { throw '缺少脚本参数。请显式传参或去掉 --launcher-no-pause 逐项填写。' }
        foreach ($field in $fields) {
            $name = $field.TrimStart('!')
            $hint = if ($settings.hints) { $settings.hints.PSObject.Properties[$name].Value }
            $label = $name
            if ($hint) { $label += "（$hint）" }
            if ($field.StartsWith('!')) { $label += "（回车使用 $newOutput）" }
            $value = (Read-Host $label).Trim()
            if (-not $value -and $field.StartsWith('!')) { $value = $newOutput }
            if (-not $value) { throw "未填写 $name，已取消。" }
            $value = $value.Trim('"') # 也兼容资源管理器“复制文件地址”带的双引号。
            if (-not $value) { throw "未填写 $name，已取消。" }
            if ($name.StartsWith('-')) { $arguments += $name }
            $arguments += $value
        }
        $arguments += @(Split-ArgumentLine (Read-Host '额外参数（可留空；路径有空格时用双引号）'))
        if ($settings.requiredArgs -and -not $arguments.Count) { throw '未填写子命令，已取消。' }
    }
    $readOnly = [bool]$settings.readOnly
    foreach ($flag in $settings.safeArgs) { if ($flag -cin $arguments) { $readOnly = $true } }
    $destination = $null
    if ($outputField -and -not $readOnly) {
        $name = $outputField.TrimStart('!')
        $paths = @()
        if ($name.StartsWith('-')) {
            for ($i = 0; $i -lt $arguments.Count; $i++) {
                if ($arguments[$i] -ieq $name -and $i + 1 -lt $arguments.Count) { $paths += $arguments[$i + 1] }
                if ($arguments[$i] -like "$name=*") { $paths += $arguments[$i].Substring($name.Length + 1) }
            }
        } else {
            $index = [array]::IndexOf($fields, $outputField)
            if ($index -lt $arguments.Count) { $paths += $arguments[$index] }
        }
        if ($paths.Count -ne 1 -or -not $paths[0] -or $paths[0].StartsWith('-')) { throw "请提供且只提供一个新的输出路径：$name" }
        $destination = if ([IO.Path]::IsPathRooted($paths[0])) { $paths[0] } else { Join-Path $root $paths[0] }
        if (Test-Path -LiteralPath $destination) { throw "输出路径已存在：$destination。请改用新路径。" }
        Write-Host "输出：$destination"
    }
    if (-not $readOnly -and -not $yes) {
        if ($noPause) { throw '此任务可能写入或覆盖脚本指定的位置。确认后请加 --launcher-yes。' }
        if ((Read-Host '此任务会运行原脚本，可能写入结果或修改工作文件。输入 RUN 确认') -cne 'RUN') { throw '已取消，未运行目标脚本。' }
    }
    if ($extension -eq 'py' -and -not (Test-Path -LiteralPath $exe -PathType Leaf)) {
        throw '未找到 .venv-spatial-validation 的 Python，请按《模型训练与调参说明》配置项目解释器。'
    }
    if ($extension -eq 'mjs') { $exe = (Get-Command $exe -CommandType Application).Source }
    if ($settings.needs -and -not (Test-Path -LiteralPath (Join-Path $directory $settings.needs) -PathType Container)) {
        throw "缺少输入目录：$(Join-Path $directory $settings.needs)"
    }
    if ($destination) {
        $outputDirectory = if ($settings.createOutputDirectory) { $destination } else { Split-Path -Parent $destination }
        if ($outputDirectory) { [void][IO.Directory]::CreateDirectory($outputDirectory) }
    }
    $status = Invoke-Child $exe ($prefix + $arguments) $directory
    Write-Host "`n结束，退出码：$status"
    exit $status
} catch {
    Write-Host $_.Exception.Message -ForegroundColor Red
    exit 1
} finally {
    if (-not $noPause) { [void](Read-Host '按回车关闭窗口') }
}
