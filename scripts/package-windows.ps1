#Requires -Version 7.2
param(
    [Parameter(Mandatory)] [string] $Destination,
    [Parameter(Mandatory)] [string] $Runtime,
    [Parameter(Mandatory)] [string] $Notices,
    [switch] $Desktop
)
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
if (!$IsWindows) { throw 'Build the Windows preview on Windows.' }
$destinationPath = [IO.Path]::GetFullPath($Destination, (Get-Location).ProviderPath)
if ([IO.Path]::GetExtension($destinationPath) -ne '.zip' -or (Test-Path -LiteralPath $destinationPath)) {
    throw 'Specify a new ZIP file.'
}
$runtimePath = (Resolve-Path -LiteralPath $Runtime).ProviderPath
if ((& $runtimePath --version) -cne 'kujo 1.10.0' -or $LASTEXITCODE -ne 0) {
    throw 'Supply the Kujo 1.10.0 Windows runtime.'
}
$noticePath = (Resolve-Path -LiteralPath $Notices).ProviderPath
$project = Split-Path -Parent $PSScriptRoot
$parent = Split-Path -Parent $destinationPath
$null = [IO.Directory]::CreateDirectory($parent)
$stage = Join-Path $parent ".overwatch-package-$([Guid]::NewGuid().ToString('N'))"
$bundle = Join-Path $stage 'overwatch-windows'
try {
    foreach ($folder in @('src', 'ui', 'fixtures', 'kujo-runtime-notices', '.build')) {
        $null = [IO.Directory]::CreateDirectory((Join-Path $bundle $folder))
    }
    foreach ($name in @('workstation.exe', 'supervisor.exe')) {
        $native = Join-Path $project ".build/$name"
        if (!(Test-Path -LiteralPath $native -PathType Leaf)) { throw 'Run scripts/build-windows.ps1 first.' }
        Copy-Item -LiteralPath $native -Destination (Join-Path $bundle '.build')
    }
    Copy-Item -LiteralPath $runtimePath -Destination (Join-Path $bundle 'kujo.exe')
    if ($Desktop) {
        $executable = Join-Path $project '.build/Overwatch.exe'
        if (!(Test-Path -LiteralPath $executable -PathType Leaf)) { throw 'Run scripts/build-windows.ps1 -Desktop first.' }
        Copy-Item -LiteralPath $executable -Destination $bundle
        $webviewNotices = Join-Path $bundle 'webview2-notices'
        $null = [IO.Directory]::CreateDirectory($webviewNotices)
        foreach ($name in @('LICENSE.txt', 'NOTICE.txt')) {
            Copy-Item -LiteralPath (Join-Path $project ".build/webview2-notices/$name") -Destination $webviewNotices
        }
    }
    foreach ($name in @('overwatch.ps1', 'LICENSE')) {
        Copy-Item -LiteralPath (Join-Path $project $name) -Destination $bundle
    }
    Copy-Item -LiteralPath (Join-Path $project 'scripts/install-windows-sensor-task.ps1') -Destination (Join-Path $bundle 'install-sensor-task.ps1')
    Copy-Item -Path (Join-Path $project 'src/*.kujo') -Destination (Join-Path $bundle 'src')
    foreach ($pattern in @('*.html', '*.css', '*.js')) {
        Copy-Item -Path (Join-Path $project "ui/$pattern") -Destination (Join-Path $bundle 'ui')
    }
    foreach ($name in @('scenario.json', 'spectrum.json')) {
        Copy-Item -LiteralPath (Join-Path $project "fixtures/$name") -Destination (Join-Path $bundle 'fixtures')
    }
    foreach ($name in @('LICENSE', 'THIRD_PARTY_NOTICES.md')) {
        Copy-Item -LiteralPath (Join-Path $noticePath $name) -Destination (Join-Path $bundle 'kujo-runtime-notices')
    }
    $opensslNotice = Join-Path $noticePath 'OPENSSL-LICENSE'
    if (Test-Path -LiteralPath $opensslNotice -PathType Leaf) {
        Copy-Item -LiteralPath $opensslNotice -Destination (Join-Path $bundle 'kujo-runtime-notices')
    }
    if ($Desktop) {
        Copy-Item -LiteralPath (Join-Path $project 'scripts/install-windows.ps1') -Destination $bundle
        $hashes = [ordered]@{}
        foreach ($file in (Get-ChildItem -LiteralPath $bundle -File -Recurse -Force | Sort-Object FullName)) {
            $name = [IO.Path]::GetRelativePath($bundle, $file.FullName).Replace([IO.Path]::DirectorySeparatorChar, [char]'/')
            $hashes[$name] = (Get-FileHash -LiteralPath $file.FullName -Algorithm SHA256).Hash.ToLowerInvariant()
        }
        @{schema = 'overwatch.windows-install/v1'; files = $hashes} | ConvertTo-Json -Depth 4 |
            Set-Content -LiteralPath (Join-Path $bundle 'overwatch-install.json') -Encoding utf8NoBOM
    }
    $archive = Join-Path $stage 'archive.zip'
    [IO.Compression.ZipFile]::CreateFromDirectory($bundle, $archive, 'Optimal', $true)
    [IO.File]::Move($archive, $destinationPath)
    Write-Output $destinationPath
} finally {
    if (Test-Path -LiteralPath $stage) { [IO.Directory]::Delete($stage, $true) }
}
