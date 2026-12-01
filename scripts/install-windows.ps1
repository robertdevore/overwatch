#Requires -Version 7.2
[CmdletBinding(DefaultParameterSetName = 'Install')]
param(
    [Parameter(ParameterSetName = 'Install')] [string] $Source = $PSScriptRoot,
    [Parameter(ParameterSetName = 'Install')] [switch] $Upgrade,
    [Parameter(Mandatory, ParameterSetName = 'Rollback')] [switch] $Rollback,
    [string] $Destination = (Join-Path ([Environment]::GetFolderPath('LocalApplicationData')) 'Programs/Overwatch')
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
if (!$IsWindows -or [Runtime.InteropServices.RuntimeInformation]::OSArchitecture -ne 'X64') {
    throw 'This package requires Windows x64.'
}

$manifestName = 'overwatch-install.json'
$requiredFiles = @('Overwatch.exe', 'kujo.exe', 'overwatch.ps1', 'install-windows.ps1',
    '.build/workstation.exe', '.build/supervisor.exe', 'src/server.kujo', 'src/collector.kujo', 'ui/index.html')
$caller = (Get-Location).ProviderPath
$target = [IO.Path]::TrimEndingDirectorySeparator([IO.Path]::GetFullPath($Destination, $caller))
$root = [IO.Path]::GetPathRoot($target)
if ($target -notmatch '^[A-Za-z]:\\' -or $target -eq $root -or [IO.DriveInfo]::new($root).DriveType -eq 'Network') {
    throw 'Choose an application directory on a local Windows drive.'
}
$parent = [IO.Path]::GetDirectoryName($target)
$previous = "$target.previous"
$lockPath = "$target.install.lock"

function Contains-Path([string] $Outer, [string] $Inner) {
    return $Outer -ieq $Inner -or
        $Inner.StartsWith(($Outer + [IO.Path]::DirectorySeparatorChar), [StringComparison]::OrdinalIgnoreCase)
}

$state = if ($env:OVERWATCH_STATE) {
    [IO.Path]::TrimEndingDirectorySeparator([IO.Path]::GetFullPath($env:OVERWATCH_STATE, $caller))
} else {
    Join-Path ([Environment]::GetFolderPath('LocalApplicationData')) 'Overwatch'
}
if ((Contains-Path $target $state) -or (Contains-Path $state $target)) {
    throw 'Choose an application folder separate from the private state directory.'
}

function Assert-PlainItem($Item) {
    if ($Item.Attributes -band [IO.FileAttributes]::ReparsePoint) {
        throw "A reparse point cannot be used for an Overwatch installation: $($Item.FullName)"
    }
}

function Assert-PlainPath([string] $Path) {
    for ($current = $Path; $current; $current = [IO.Path]::GetDirectoryName($current)) {
        $entry = Get-Item -LiteralPath $current -Force -ErrorAction SilentlyContinue
        if ($entry) { Assert-PlainItem $entry }
    }
}

function Assert-Bundle([string] $Path) {
    Assert-PlainPath $Path
    $rootDirectory = Get-Item -LiteralPath $Path -Force
    if ($rootDirectory -isnot [IO.DirectoryInfo]) { throw 'Expected an Overwatch application directory.' }
    $files = [Collections.Generic.Dictionary[string,IO.FileInfo]]::new([StringComparer]::OrdinalIgnoreCase)
    $pending = [Collections.Generic.Stack[IO.DirectoryInfo]]::new()
    $pending.Push($rootDirectory)
    while ($pending.Count) {
        foreach ($entry in $pending.Pop().EnumerateFileSystemInfos()) {
            Assert-PlainItem $entry
            if ($entry -is [IO.DirectoryInfo]) {
                $pending.Push($entry)
            } else {
                $relative = [IO.Path]::GetRelativePath($Path, $entry.FullName).Replace([IO.Path]::DirectorySeparatorChar, [char]'/')
                $files.Add($relative, $entry)
            }
        }
    }
    foreach ($name in @($manifestName) + $requiredFiles) {
        if (!$files.ContainsKey($name)) { throw "The Overwatch package is missing $name." }
    }
    $manifest = Get-Content -LiteralPath $files[$manifestName].FullName -Raw | ConvertFrom-Json -AsHashtable
    if ($manifest['schema'] -cne 'overwatch.windows-install/v1' -or
        $manifest['files'] -isnot [System.Collections.IDictionary] -or
        $manifest['files'].Count -ne $files.Count - 1) {
        throw 'The Overwatch package file list does not match its manifest.'
    }
    foreach ($name in $files.Keys) {
        if ($name -ceq $manifestName) { continue }
        $hash = $manifest['files'][$name]
        if ($hash -notmatch '^[0-9a-fA-F]{64}$' -or
            (Get-FileHash -LiteralPath $files[$name].FullName -Algorithm SHA256).Hash -ne $hash) {
            throw "The Overwatch package checksum does not match for $name."
        }
    }
}

function Assert-Stopped([string] $Path) {
    $prefix = $Path + [IO.Path]::DirectorySeparatorChar
    foreach ($process in (Get-Process -Name Overwatch, kujo, supervisor -ErrorAction SilentlyContinue)) {
        if ($process.Path -and $process.Path.StartsWith($prefix, [StringComparison]::OrdinalIgnoreCase)) {
            throw 'Close the installed Overwatch application and its services before changing the installation.'
        }
    }
}

function Move-Replacement([string] $Incoming, [string] $Current, [string] $Backup) {
    if ([IO.Directory]::Exists($Current)) { [IO.Directory]::Move($Current, $Backup) }
    try {
        [IO.Directory]::Move($Incoming, $Current)
    } catch {
        if ([IO.Directory]::Exists($Backup) -and ![IO.Directory]::Exists($Current)) {
            [IO.Directory]::Move($Backup, $Current)
        }
        throw
    }
}

Assert-PlainPath $parent
$null = [IO.Directory]::CreateDirectory($parent)
Assert-PlainPath $lockPath
try {
    $lock = [IO.File]::Open($lockPath, [IO.FileMode]::OpenOrCreate, [IO.FileAccess]::ReadWrite, [IO.FileShare]::None)
} catch [IO.IOException] {
    throw 'Could not lock this Overwatch installation. Check for another installer or an inaccessible path.'
}
$stage = $null
try {
    Assert-PlainPath $target
    Assert-PlainPath $previous
    Assert-Stopped $target
    if ($Rollback) {
        Assert-Bundle $previous
        Assert-Stopped $previous
        if (Test-Path -LiteralPath $target) { Assert-Bundle $target }
        $swap = "$target.rollback-$([Guid]::NewGuid().ToString('N'))"
        Move-Replacement $previous $target $swap
        if ([IO.Directory]::Exists($swap)) { [IO.Directory]::Move($swap, $previous) }
    } else {
        $sourcePath = [IO.Path]::TrimEndingDirectorySeparator([IO.Path]::GetFullPath($Source, $caller))
        Assert-Bundle $sourcePath
        if ($Upgrade) {
            Assert-Bundle $target
            if (Test-Path -LiteralPath $previous) { throw 'Move the previous installation away or use -Rollback first.' }
        } elseif (Test-Path -LiteralPath $target) {
            throw 'Overwatch is already installed. Use -Upgrade to replace this installation.'
        } elseif (Test-Path -LiteralPath $previous) {
            throw 'Use -Rollback to restore the previous installation.'
        }
        if ((Contains-Path $target $sourcePath) -or (Contains-Path $sourcePath $target)) {
            throw 'Extract the incoming package to a separate directory before installing.'
        }
        $stage = Join-Path $parent ".overwatch-install-$([Guid]::NewGuid().ToString('N'))"
        Copy-Item -LiteralPath $sourcePath -Destination $stage -Recurse
        Assert-Bundle $stage
        Move-Replacement $stage $target $previous
    }
    Write-Output (Join-Path $target 'Overwatch.exe')
} finally {
    try {
        if ($stage -and [IO.Directory]::Exists($stage)) { [IO.Directory]::Delete($stage, $true) }
    } finally {
        $lock.Dispose()
    }
}
