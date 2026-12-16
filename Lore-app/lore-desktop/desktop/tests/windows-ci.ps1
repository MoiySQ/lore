param([string] $SettingsFile)

$ErrorActionPreference = 'Stop'

function Invoke-DesktopChecks([string] $Node) {
    foreach ($test in @(
        @{ File = 'installer-smoke.cjs'; Args = @() },
        @{ File = 'smoke.cjs'; Args = @() },
        @{ File = 'smoke.cjs'; Args = @('--release') }
    )) {
        $arguments = $test.Args
        & $Node (Join-Path $PSScriptRoot $test.File) @arguments
        if ($LASTEXITCODE -ne 0) {
            throw "$($test.File) exited with code $LASTEXITCODE."
        }
    }
}

function Test-IsAdministrator {
    $identity = [Security.Principal.WindowsIdentity]::GetCurrent()
    $principal = [Security.Principal.WindowsPrincipal]::new($identity)
    return $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
}

if ($SettingsFile) {
    $settings = Get-Content -LiteralPath $SettingsFile -Raw | ConvertFrom-Json
    $exitCode = 1
    try {
        & {
            if (Test-IsAdministrator) {
                throw 'The WebView2 checks require a standard Windows process token.'
            }
            foreach ($entry in $settings.Environment.PSObject.Properties) {
                [Environment]::SetEnvironmentVariable($entry.Name, $entry.Value)
            }
            $env:LORE_RELEASE_DIR = $settings.ReleaseDirectory
            Invoke-DesktopChecks $settings.Node
        } *> $settings.Log
        $exitCode = 0
    } catch {
        Add-Content -LiteralPath $settings.Log -Value $_.ToString()
    } finally {
        Set-Content -LiteralPath $settings.Result -Value $exitCode
    }
    exit $exitCode
}

$node = (Get-Command node.exe).Source
if (!(Test-IsAdministrator)) {
    Invoke-DesktopChecks $node
    return
}

# Hosted Windows jobs can start elevated. WebView2's DevTools listener may be
# unavailable at that integrity level even though the application is running.
# Run only the UI smoke tests with the interactive user's standard token.
$scratch = [IO.Directory]::CreateTempSubdirectory('lore-ci-').FullName
$taskName = 'Lore desktop smoke ' + [Guid]::NewGuid().ToString('N')
$settings = @{
    Node = $node
    Environment = @{}
    ReleaseDirectory = $env:LORE_RELEASE_DIR
    Log = Join-Path $scratch 'checks.log'
    Result = Join-Path $scratch 'result.txt'
}
foreach ($name in 'PATH', 'CARGO_HOME', 'RUSTUP_HOME', 'RUSTUP_TOOLCHAIN', 'CARGO_TARGET_DIR', 'LORE_CARGO', 'STUDYMATE_CARGO') {
    $value = [Environment]::GetEnvironmentVariable($name)
    if ($value) { $settings.Environment[$name] = $value }
}
$settingsFile = Join-Path $scratch 'settings.json'
$settings | ConvertTo-Json | Set-Content -LiteralPath $settingsFile -Encoding utf8
$identity = [Security.Principal.WindowsIdentity]::GetCurrent()
$principal = New-ScheduledTaskPrincipal -UserId $identity.Name -LogonType Interactive -RunLevel Limited
$arguments = '-NoProfile -NonInteractive -WindowStyle Hidden -File "{0}" -SettingsFile "{1}"' -f $PSCommandPath, $settingsFile
$action = New-ScheduledTaskAction -Execute (Get-Process -Id $PID).Path -Argument $arguments -WorkingDirectory (Get-Location).Path
$limits = New-ScheduledTaskSettingsSet -ExecutionTimeLimit (New-TimeSpan -Minutes 8)
Register-ScheduledTask -TaskName $taskName -Principal $principal -Action $action -Settings $limits | Out-Null
try {
    Start-ScheduledTask -TaskName $taskName
    $deadline = (Get-Date).AddMinutes(8)
    while (!(Test-Path -LiteralPath $settings.Result) -and (Get-Date) -lt $deadline) {
        Start-Sleep -Seconds 2
    }
    if (Test-Path -LiteralPath $settings.Log) {
        Get-Content -LiteralPath $settings.Log
    }
    if (!(Test-Path -LiteralPath $settings.Result)) {
        $taskResult = (Get-ScheduledTaskInfo -TaskName $taskName).LastTaskResult
        throw "The standard-user desktop checks timed out. Task result: $taskResult."
    }
    if ([int](Get-Content -LiteralPath $settings.Result -Raw) -ne 0) {
        throw 'The standard-user desktop checks failed.'
    }
} finally {
    Stop-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue
    Unregister-ScheduledTask -TaskName $taskName -Confirm:$false
}
