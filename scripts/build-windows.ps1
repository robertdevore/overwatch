#Requires -Version 7.2
param([switch] $Desktop)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
if (!$IsWindows -or [Runtime.InteropServices.RuntimeInformation]::OSArchitecture -ne 'X64') {
    throw 'Build the experimental adapter on Windows x64.'
}
if (!(Get-Command cl.exe -CommandType Application -ErrorAction SilentlyContinue)) {
    $vswhere = Join-Path ${env:ProgramFiles(x86)} 'Microsoft Visual Studio/Installer/vswhere.exe'
    $installation = & $vswhere -latest -products '*' -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath
    if (!$installation) { throw 'Install the Visual Studio x64 C++ build tools and Windows SDK.' }
    & (Join-Path $installation 'Common7/Tools/Launch-VsDevShell.ps1') -Arch amd64 -HostArch amd64 -SkipAutomaticLocation
}

$project = Split-Path -Parent $PSScriptRoot
Push-Location -LiteralPath $project
try {
    $null = [IO.Directory]::CreateDirectory((Join-Path $project '.build'))
    & cl.exe /nologo /std:c11 /W4 /WX /O2 /MT /c /Fo.build/windows-resources.obj adapters/windows_resources.c
    if ($LASTEXITCODE -ne 0) { throw 'Windows resource adapter compilation failed.' }
    & cl.exe /nologo /std:c11 /W4 /WX /O2 /MT /c /Fo.build/windows-icmp.obj adapters/windows_icmp.c
    if ($LASTEXITCODE -ne 0) { throw 'Windows ICMP adapter compilation failed.' }
    & cl.exe /nologo /std:c11 /W4 /WX /O2 /MT /c /Fo.build/windows-dns.obj adapters/windows_dns.c
    if ($LASTEXITCODE -ne 0) { throw 'Windows DNS adapter compilation failed.' }
    & cl.exe /nologo /std:c11 /W4 /WX /O2 /MT /Fo.build/windows-adapter.obj /Fe.build/workstation.exe adapters/windows.c .build/windows-resources.obj .build/windows-icmp.obj .build/windows-dns.obj dnsapi.lib iphlpapi.lib ws2_32.lib
    if ($LASTEXITCODE -ne 0) { throw 'Windows adapter compilation failed.' }
    & cl.exe /nologo /std:c11 /W4 /WX /O2 /MT /Fo.build/windows-supervisor.obj /Fe.build/supervisor.exe adapters/windows_supervisor.c
    if ($LASTEXITCODE -ne 0) { throw 'Windows supervisor compilation failed.' }
    if ($Desktop) {
        $version = '1.0.4370.26'
        $package = Join-Path $project ".build/webview2-sdk-$version.nupkg"
        $digest = '1c0dacac84b70109b3fd42f90c53a0ba942abc3a87590d7a4e0ccd86e4a06cf4'
        if (!(Test-Path -LiteralPath $package -PathType Leaf)) {
            $download = "$package.$([Guid]::NewGuid().ToString('N'))"
            try {
                Invoke-WebRequest "https://api.nuget.org/v3-flatcontainer/microsoft.web.webview2/$version/microsoft.web.webview2.$version.nupkg" -OutFile $download
                if ((Get-FileHash -LiteralPath $download -Algorithm SHA256).Hash -ne $digest) {
                    throw 'WebView2 SDK checksum mismatch.'
                }
                [IO.File]::Move($download, $package)
            } finally {
                [IO.File]::Delete($download)
            }
        }
        if ((Get-FileHash -LiteralPath $package -Algorithm SHA256).Hash -ne $digest) {
            throw 'WebView2 SDK checksum mismatch.'
        }
        $sdk = Join-Path $project ".build/.webview2-$([Guid]::NewGuid().ToString('N'))"
        try {
            [IO.Compression.ZipFile]::ExtractToDirectory($package, $sdk)
            $include = Join-Path $sdk 'build/native/include'
            $loader = Join-Path $sdk 'build/native/x64/WebView2LoaderStatic.lib'
            & cl.exe /nologo /std:c++20 /EHsc /utf-8 /W4 /WX /O2 /MT /DUNICODE /D_UNICODE "/I$include" /Fo.build/windows-desktop.obj /Fe.build/Overwatch.exe desktop/windows.cpp $loader /link /SUBSYSTEM:WINDOWS advapi32.lib bcrypt.lib winhttp.lib ws2_32.lib ole32.lib oleaut32.lib shell32.lib shlwapi.lib version.lib user32.lib gdi32.lib uuid.lib
            if ($LASTEXITCODE -ne 0) { throw 'Windows desktop compilation failed.' }
            $notices = Join-Path $project '.build/webview2-notices'
            $null = [IO.Directory]::CreateDirectory($notices)
            foreach ($name in @('LICENSE.txt', 'NOTICE.txt')) {
                Copy-Item -LiteralPath (Join-Path $sdk $name) -Destination $notices
            }
        } finally {
            if (Test-Path -LiteralPath $sdk) { [IO.Directory]::Delete($sdk, $true) }
        }
    }
} finally {
    Pop-Location
}
