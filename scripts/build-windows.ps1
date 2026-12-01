#Requires -Version 7.2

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
} finally {
    Pop-Location
}
