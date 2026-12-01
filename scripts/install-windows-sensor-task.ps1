#Requires -Version 7.2
[CmdletBinding(DefaultParameterSetName = 'Agent')]
param(
    [Parameter(Mandatory, ParameterSetName = 'Agent')] [switch] $Agent,
    [Parameter(Mandatory, ParameterSetName = 'Receiver')] [switch] $Receiver,
    [Parameter(Mandatory)] [ValidatePattern('^[A-Za-z0-9_.-]{1,64}$')] [string] $Id,
    [Parameter(Mandatory)] [ValidatePattern('^[A-Za-z0-9_.-]{1,64}$')] [string] $Address,
    [Parameter(Mandatory)] [ValidateRange(1024, 65535)] [int] $Port,
    [Parameter(Mandatory)] [string] $Certificate,
    [Parameter(Mandatory)] [string] $Credential,
    [Parameter(Mandatory, ParameterSetName = 'Agent')] [ValidatePattern('^[a-f0-9]{64}$')] [string] $Pin,
    [Parameter(ParameterSetName = 'Agent')] [ValidateRange(15, 120)] [int] $Interval = 30,
    [string] $State,
    [switch] $Run
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
if (!$IsWindows) { throw 'Task Scheduler setup requires Windows.' }
if ($Id -in @('.', '..', 'local', 'synthetic', 'workstation')) { throw 'Use an enrolled sensor or receiver identifier.' }
if ($Receiver) {
    $ip = $null
    if (![Net.IPAddress]::TryParse($Address, [ref]$ip) -or $ip.AddressFamily -ne 'InterNetwork' -or $ip.ToString() -cne $Address) {
        throw 'Specify loopback or an explicit private IPv4 bind.'
    }
    $bytes = $ip.GetAddressBytes()
    if ($Address -ne '127.0.0.1' -and $bytes[0] -ne 10 -and
        !($bytes[0] -eq 172 -and $bytes[1] -ge 16 -and $bytes[1] -le 31) -and
        !($bytes[0] -eq 192 -and $bytes[1] -eq 168)) {
        throw 'Specify loopback or an explicit private IPv4 bind.'
    }
}

$bundle = $PSScriptRoot
$launcher = Join-Path $bundle 'overwatch.ps1'
if (!(Test-Path -LiteralPath $launcher -PathType Leaf)) { throw 'Run this helper from the installed Overwatch bundle.' }
$caller = (Get-Location).ProviderPath
$localData = [Environment]::GetFolderPath('LocalApplicationData')
$workstation = Join-Path $localData 'Overwatch'
$State = if ($State) { [IO.Path]::GetFullPath($State, $caller) }
    elseif ($Agent) { Join-Path $localData "Overwatch Sensor $Id" }
    else { $workstation }
$State = [IO.Path]::TrimEndingDirectorySeparator($State)
$protectedState = @($bundle)
if ($Agent) { $protectedState += $workstation }
foreach ($reserved in $protectedState) {
    if ($State -ieq $reserved -or $State.StartsWith($reserved + '\', [StringComparison]::OrdinalIgnoreCase) -or
        $reserved.StartsWith($State + '\', [StringComparison]::OrdinalIgnoreCase)) {
        throw 'Use a state directory separate from the application and the other sensor role.'
    }
}
$Certificate = [IO.Path]::GetFullPath($Certificate, $caller)
$Credential = [IO.Path]::GetFullPath($Credential, $caller)
foreach ($file in @($Certificate, $Credential)) {
    if (!(Test-Path -LiteralPath $file -PathType Leaf)) { throw 'Supply existing TLS and credential files.' }
}

if ($Run) {
    $env:OVERWATCH_STATE = $State
    if ($Agent) {
        $env:OVERWATCH_STOP_FILE = Join-Path $State 'sensor-stop'
        & $launcher sensor-agent $Id $Address $Port $Certificate $Pin $Credential network $Interval
    } else {
        & $launcher sensor-listen $Address $Port $Certificate $Credential
    }
    exit $LASTEXITCODE
}

function Quote-Argument([string] $Value) {
    # Quote once for each Windows argv boundary, doubling backslashes before a quote.
    $escaped = [regex]::Replace($Value, '(\\*)"', '$1$1\"')
    $escaped = [regex]::Replace($escaped, '(\\+)$', '$1$1')
    return '"' + $escaped + '"'
}

$supervisor = Join-Path $bundle '.build/supervisor.exe'
$pwsh = Join-Path $PSHOME 'pwsh.exe'
foreach ($path in @($bundle, $PSCommandPath, $supervisor, $pwsh, $Certificate, $Credential, $State)) {
    if ($path -match '[%\x00-\x1f]') { throw 'Task paths must avoid percent signs and control characters.' }
}
if (!(Test-Path -LiteralPath $supervisor -PathType Leaf)) { throw 'The packaged Windows supervisor is required.' }
$role = if ($Agent) { 'Agent' } else { 'Receiver' }
$name = "Overwatch Sensor $role $Id"
if (Get-ScheduledTask -TaskPath '\' -TaskName $name -ErrorAction SilentlyContinue) {
    throw "An existing task already uses the name $name."
}
$childArguments = @('-NoLogo', '-NoProfile', '-NonInteractive', '-File', $PSCommandPath, '-Run', "-$role", '-Id', $Id,
    '-Address', $Address, '-Port', $Port, '-Certificate', $Certificate, '-Credential', $Credential, '-State', $State)
if ($Agent) { $childArguments += @('-Pin', $Pin, '-Interval', $Interval) }
$childCommand = ($childArguments | ForEach-Object { Quote-Argument $_ }) -join ' '
$arguments = (@('--sensor-task', $pwsh, $childCommand) | ForEach-Object { Quote-Argument $_ }) -join ' '
$identity = [Security.Principal.WindowsIdentity]::GetCurrent()
$action = New-ScheduledTaskAction -Execute $supervisor -Argument $arguments -WorkingDirectory $bundle
$principal = New-ScheduledTaskPrincipal -UserId $identity.User.Value -LogonType Interactive -RunLevel Limited
$trigger = New-ScheduledTaskTrigger -AtLogOn -User $identity.Name
$settings = New-ScheduledTaskSettingsSet -Disable -MultipleInstances IgnoreNew -ExecutionTimeLimit ([TimeSpan]::Zero)
$null = Register-ScheduledTask -TaskName $name -TaskPath '\' -Action $action -Trigger $trigger -Settings $settings -Principal $principal
Write-Output $name
