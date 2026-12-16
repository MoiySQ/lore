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
    try {
        & {
            if (Test-IsAdministrator) {
                throw 'The WebView2 checks require a standard Windows process token.'
            }
            $identity = [Security.Principal.WindowsIdentity]::GetCurrent()
            $profileKey = "HKLM:\SOFTWARE\Microsoft\Windows NT\CurrentVersion\ProfileList\$($identity.User.Value)"
            $profile = Get-ItemPropertyValue -LiteralPath $profileKey -Name ProfileImagePath
            $env:USERPROFILE = [Environment]::ExpandEnvironmentVariables($profile)
            $env:LOCALAPPDATA = Join-Path $env:USERPROFILE 'AppData/Local'
            $env:APPDATA = Join-Path $env:USERPROFILE 'AppData/Roaming'
            $env:TEMP = Join-Path (Split-Path -Parent $SettingsFile) 'Temp'
            $env:TMP = $env:TEMP
            New-Item -ItemType Directory -Force -Path $env:TEMP | Out-Null
            $env:LORE_RELEASE_DIR = $settings.ReleaseDirectory
            $env:LORE_TEST_SOURCE_EXE = $settings.SourceExecutable
            Invoke-DesktopChecks $settings.Node
        } *> $settings.Log
        exit 0
    } catch {
        Add-Content -LiteralPath $settings.Log -Value $_.ToString()
        exit 1
    }
}

$node = (Get-Command node.exe).Source
if (!(Test-IsAdministrator)) {
    Invoke-DesktopChecks $node
    return
}
if ($env:GITHUB_ACTIONS -ne 'true') {
    throw 'Run the desktop checks as a standard Windows user.'
}

# Hosted images can keep an administrator token even for a limited scheduled
# task. Build as the runner, then run smoke checks as a fresh standard user.
$project = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$release = $env:LORE_RELEASE_DIR
if (!$release) { $release = Join-Path $project 'desktop/release' }
$scratch = [IO.Directory]::CreateTempSubdirectory('lore-ci-').FullName
$sourceExecutable = Join-Path $scratch 'Lore.exe'
Copy-Item -LiteralPath (Join-Path $release 'Lore/Lore.exe') -Destination $sourceExecutable
& $node -e 'require("./desktop/build.cjs").buildFrontend(".next-desktop")'
if ($LASTEXITCODE -ne 0) { throw 'Source frontend build failed.' }
$settings = @{
    Node = $node
    ReleaseDirectory = $release
    SourceExecutable = $sourceExecutable
    Log = Join-Path $scratch 'checks.log'
}
$settingsFile = Join-Path $scratch 'settings.json'
$settings | ConvertTo-Json | Set-Content -LiteralPath $settingsFile -Encoding utf8
$name = 'LoreCI_' + [Guid]::NewGuid().ToString('N').Substring(0, 10)
$password = ConvertTo-SecureString ('aZ9!' + [Guid]::NewGuid().ToString('N')) -AsPlainText -Force
$user = New-LocalUser -Name $name -Password $password -Description 'Temporary Lore CI smoke-test account'
try {
    $users = Get-LocalGroup -SID 'S-1-5-32-545'
    if (!(Get-LocalGroupMember -Group $users | Where-Object SID -eq $user.SID)) {
        Add-LocalGroupMember -Group $users -Member $user
    }
    $acl = @(
        @{ Path = $project; Access = '(OI)(CI)RX' },
        @{ Path = $release; Access = '(OI)(CI)RX' },
        @{ Path = (Join-Path $project 'frontend/.next-desktop'); Access = '(OI)(CI)M' },
        @{ Path = $scratch; Access = '(OI)(CI)M' }
    )
    foreach ($entry in $acl) {
        & icacls.exe $entry.Path /grant ('*{0}:{1}' -f $user.SID.Value, $entry.Access) | Out-Null
        if ($LASTEXITCODE -ne 0) { throw "Unable to grant smoke test access to $($entry.Path)." }
    }
    $credential = [PSCredential]::new("$env:COMPUTERNAME\$name", $password)
    $arguments = '-NoProfile -NonInteractive -File "{0}" -SettingsFile "{1}"' -f $PSCommandPath, $settingsFile
    $child = Start-Process -FilePath (Get-Process -Id $PID).Path -ArgumentList $arguments -Credential $credential -LoadUserProfile -UseNewEnvironment -WorkingDirectory $project -WindowStyle Hidden -PassThru -Wait
    if (Test-Path -LiteralPath $settings.Log) {
        Get-Content -LiteralPath $settings.Log
    }
    if ($child.ExitCode -ne 0) {
        throw "Standard-user desktop checks exited with code $($child.ExitCode)."
    }
} finally {
    Remove-LocalUser -SID $user.SID
}
