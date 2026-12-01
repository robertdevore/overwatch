#Requires -Version 7.2

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
if (!$IsWindows) { throw 'Use ./overwatch on this platform.' }

$command = if ($args.Count) { $args[0] } else { 'help' }
$cliCommands = @('version', 'capabilities', 'init', 'status', 'demo', 'observations', 'verify',
    'diagnostics', 'radio-replay', 'timeline', 'synthetic-report', 'network-configuration', 'network-routes', 'dns-configuration', 'module-interfaces')
if ($command -eq 'help') {
    'Overwatch Windows headless preview'
    'auth-init | dashboard | init | demo | status | verify | capabilities | diagnostics | version'
    'observations [module] | timeline SOURCE [SINCE UNTIL] | radio-replay | synthetic-report'
    'network-configuration | network-routes | dns-configuration | module-interfaces network'
    exit 0
}
if ($command -notin (@('auth-init', 'dashboard') + $cliCommands)) {
    throw 'Run .\overwatch.ps1 help for the Windows preview commands.'
}
if ($command -in @('auth-init', 'dashboard') -and $args.Count -ne 1) {
    throw "$command takes no arguments."
}

$project = $PSScriptRoot
$runtime = Join-Path $project 'kujo.exe'
if (!(Test-Path -LiteralPath $runtime -PathType Leaf)) {
    $runtime = (Get-Command kujo.exe -CommandType Application).Source
}
if ((& $runtime --version) -cne 'kujo 1.10.0' -or $LASTEXITCODE -ne 0) {
    throw 'The Windows preview requires Kujo 1.10.0.'
}

$identity = [System.Security.Principal.WindowsIdentity]::GetCurrent().User
$aclExtensions = [System.IO.FileSystemAclExtensions]
$sections = [System.Security.AccessControl.AccessControlSections]'Owner,Access'
$sidType = [System.Security.Principal.SecurityIdentifier]
$administrators = [System.Security.Principal.SecurityIdentifier]::new([System.Security.Principal.WellKnownSidType]::BuiltinAdministratorsSid, $null)
$caller = (Get-Location).ProviderPath
$state = if ($env:OVERWATCH_STATE) {
    [IO.Path]::GetFullPath($env:OVERWATCH_STATE, $caller)
} else {
    Join-Path ([Environment]::GetFolderPath('LocalApplicationData')) 'Overwatch'
}
$driveRoot = [IO.Path]::GetPathRoot($state)
if ($state -notmatch '^[A-Za-z]:\\' -or $driveRoot -eq $state -or
    [IO.DriveInfo]::new($driveRoot).DriveType -eq [IO.DriveType]::Network) {
    throw 'Use a private state directory on a local Windows drive.'
}

function Assert-PlainPath($Entry) {
    if ($Entry.Attributes -band [IO.FileAttributes]::ReparsePoint) {
        throw "A reparse point cannot be used for Overwatch state: $($Entry.FullName)"
    }
}

function Assert-OwnerOnly($Entry) {
    Assert-PlainPath $Entry
    $security = $aclExtensions::GetAccessControl($Entry, $sections)
    $rules = $security.GetAccessRules($true, $true, $sidType)
    $owner = $security.GetOwner($sidType)
    # An elevated Windows token can default the owner of a created file to Administrators.
    $trustedOwner = $owner -eq $identity -or ($Entry -is [IO.FileInfo] -and $owner -eq $administrators)
    if (!$trustedOwner -or !$rules.Count -or ($rules | Where-Object { $_.IdentityReference -ne $identity })) {
        throw "Overwatch state access must be limited to its owner: $($Entry.FullName)"
    }
}

function Initialize-PrivateDirectory([string] $Path) {
    $directory = [IO.DirectoryInfo]::new($Path)
    for ($parent = $directory.Parent; $null -ne $parent; $parent = $parent.Parent) {
        Assert-PlainPath $parent
    }
    if (!$directory.Parent.Exists) { throw 'Create the parent of OVERWATCH_STATE first.' }
    if (!$directory.Exists) {
        $security = [System.Security.AccessControl.DirectorySecurity]::new()
        $security.SetOwner($identity)
        $security.SetAccessRuleProtection($true, $false)
        $rule = [System.Security.AccessControl.FileSystemAccessRule]::new(
            $identity, 'FullControl', 'ContainerInherit,ObjectInherit', 'None', 'Allow')
        $security.AddAccessRule($rule)
        $aclExtensions::Create($directory, $security)
        $directory.Refresh()
    }
    Assert-OwnerOnly $directory
    return $directory
}

$directory = Initialize-PrivateDirectory $state
foreach ($entry in $directory.EnumerateFileSystemInfos()) {
    Assert-OwnerOnly $entry
}
$key = Join-Path $state 'dashboard-key'
if ($command -eq 'auth-init') {
    $text = [Convert]::ToHexString([Security.Cryptography.RandomNumberGenerator]::GetBytes(32)).ToLowerInvariant()
    $bytes = [Text.Encoding]::ASCII.GetBytes($text + "`n")
    $temporary = Join-Path $state ".key-$([Guid]::NewGuid().ToString('N'))"
    try {
        $file = [IO.File]::Open($temporary, [IO.FileMode]::CreateNew, [IO.FileAccess]::Write, [IO.FileShare]::None)
        try { $file.Write($bytes, 0, $bytes.Length) } finally { $file.Dispose() }
        [IO.File]::Move($temporary, $key)
    } finally {
        [IO.File]::Delete($temporary)
    }
    Write-Output $key
    exit 0
}

$settings = @{
    OVERWATCH_STATE = $state
    OVERWATCH_NATIVE_PLATFORM = 'windows-x64-preview'
    OVERWATCH_DESKTOP_KEY = $null
    KUJO_MODULE_PATH = $project
    KUJO_HTTP_SERVER_MAX_IN_FLIGHT = '8'
    KUJO_HTTP_SERVER_READ_TIMEOUT_MS = '2500'
}
$previous = @{}
foreach ($name in $settings.Keys) {
    $previous[$name] = [Environment]::GetEnvironmentVariable($name)
    [Environment]::SetEnvironmentVariable($name, $settings[$name])
}
Push-Location -LiteralPath $project
try {
    $permissions = @('--untrusted', '--allow-clock', '--allow-env-read', '--allow-database', '--allow-fs-read', '--allow-process-exec')
    if ($command -eq 'dashboard') {
        if (!(Test-Path -LiteralPath $key -PathType Leaf)) { throw 'Run .\overwatch.ps1 auth-init first.' }
        $null = Initialize-PrivateDirectory (Join-Path $state 'request-spool')
        & $runtime run --scheduler-no-timeout @permissions --allow-fs-write --allow-fs-delete --allow-net-server src/server.kujo --
    } else {
        & $runtime run @permissions src/cli.kujo -- @args
    }
    $status = $LASTEXITCODE
} finally {
    Pop-Location
    foreach ($name in $previous.Keys) {
        [Environment]::SetEnvironmentVariable($name, $previous[$name])
    }
}
exit $status
