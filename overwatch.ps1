#Requires -Version 7.2

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
if (!$IsWindows) { throw 'Use ./overwatch on this platform.' }

$command = if ($args.Count) { $args[0] } else { 'help' }
$cliCommands = @('version', 'capabilities', 'config-validate', 'init', 'status', 'doctor', 'demo', 'observations', 'verify',
    'diagnostics', 'radio-replay', 'timeline', 'synthetic-report', 'network-configuration', 'network-routes',
    'dns-configuration', 'module-interfaces', 'module', 'module-interface', 'icmp-health', 'dns-health', 'availability', 'availability-disable',
    'jobs', 'schedule', 'job-enable', 'job-runs', 'job-result', 'jobs-tick',
    'sensors', 'sensor-enroll', 'sensor-rotate', 'sensor-revoke', 'sensor-readings', 'sensor-outbox-status')
if ($command -eq 'help') {
    'Overwatch Windows headless preview'
    'auth-init | start | stop [PID] | dashboard | init | demo | status | doctor | verify | capabilities | diagnostics | config-validate | version'
    'observations [module] | timeline SOURCE [SINCE UNTIL] | radio-replay | synthetic-report'
    'network-configuration | network-routes | dns-configuration | module-interfaces network'
    'module network enable|disable SECONDS | module-interface network auto|if-INDEX | collect [once]'
    'icmp-health | icmp-health authorize TARGET_IP REQUESTS | icmp-health disable'
    'dns-health | dns-health authorize RESOLVER_IP PORT ABSOLUTE_NAME A|AAAA | dns-health disable'
    'jobs | schedule NAME report TYPE SOURCE MINUTES | schedule NAME verify|retain|sensor-diagnostics MINUTES'
    'schedule NAME baseline-evaluation local|synthetic|sensor|router MINUTES'
    'schedule NAME asset-availability local|sensor|router MINUTES'
    'job-enable NAME on|off | job-runs NAME | job-result RUN_ID [FORMAT] | jobs-tick'
    'availability | availability icmp SERIES COUNT RANK | availability-disable icmp SERIES'
    'sensors | sensor-readings MODULE | sensor-enroll ID LABEL SCOPE MODULES TOKEN_FILE | sensor-rotate ID TOKEN_FILE | sensor-revoke ID'
    'sensor-token-init creates an owner-only sensor-token file in the selected state directory'
    'sensor-outbox-status'
    'sensor-listen PRIVATE_BIND PORT CERT_PEM KEY_PEM | sensor-agent ID HOST PORT CA_PEM CERT_SHA256 TOKEN_FILE network SECONDS [once]'
    exit 0
}
if ($command -notin (@('auth-init', 'sensor-token-init', 'start', 'stop', 'dashboard', 'collect', 'desktop-session', 'sensor-agent', 'sensor-listen') + $cliCommands)) {
    throw 'Run .\overwatch.ps1 help for the Windows preview commands.'
}
$sensorCounts = @{'sensors' = 1; 'sensor-readings' = 2; 'sensor-enroll' = 6; 'sensor-rotate' = 3; 'sensor-revoke' = 2; 'sensor-listen' = 5}
if ($sensorCounts.ContainsKey($command) -and $args.Count -ne $sensorCounts[$command]) {
    throw 'Run .\overwatch.ps1 help for the sensor arguments.'
}
if ($command -eq 'sensor-agent' -and ($args.Count -notin @(9, 10) -or ($args.Count -eq 10 -and $args[9] -cne 'once'))) {
    throw 'Run .\overwatch.ps1 help for the sensor-agent arguments.'
}
if ($command -in @('auth-init', 'sensor-token-init', 'start', 'dashboard', 'desktop-session') -and $args.Count -ne 1) {
    throw "$command takes no arguments."
}

$desktopSession = $command -eq 'desktop-session'
$desktopKey = $null
$desktopStop = $null
$desktopParent = $null
if ($desktopSession) {
    if ($env:OVERWATCH_DESKTOP_KEY -cnotmatch '^[a-f0-9]{64}$' -or
        $env:OVERWATCH_DESKTOP_STOP_EVENT -cnotmatch '^Local\\Overwatch-[a-f0-9]{32}$' -or
        $env:OVERWATCH_DESKTOP_PARENT -notmatch '^[1-9][0-9]{0,9}$' -or
        [ulong]$env:OVERWATCH_DESKTOP_PARENT -gt [uint32]::MaxValue -or
        $env:OVERWATCH_PORT -notmatch '^[0-9]{4,5}$' -or
        [int]$env:OVERWATCH_PORT -lt 1024 -or [int]$env:OVERWATCH_PORT -gt 65535) {
        throw 'The desktop host must supply a private session key, loopback port, stop event, and process ID.'
    }
    $desktopKey = $env:OVERWATCH_DESKTOP_KEY
    $desktopStop = $env:OVERWATCH_DESKTOP_STOP_EVENT
    $desktopParent = $env:OVERWATCH_DESKTOP_PARENT
}

if ($command -eq 'collect' -and ($args.Count -gt 2 -or ($args.Count -eq 2 -and $args[1] -cne 'once'))) {
    throw 'collect takes only the optional word once.'
}
if ($command -eq 'schedule' -and $args.Count -gt 2 -and $args[2] -notin @('report', 'verify', 'retain', 'sensor-diagnostics', 'baseline-evaluation', 'asset-availability')) {
    throw 'Run .\overwatch.ps1 help for supported workflow types.'
}
if ($command -in @('module', 'module-interface') -and ($args.Count -lt 2 -or $args[1] -cne 'network')) {
    throw 'Windows collection supports the Network module.'
}
if ($command -eq 'module-interface' -and ($args.Count -ne 3 -or $args[2] -cnotmatch '^(auto|if-[1-9][0-9]{0,9})$')) {
    throw 'Select auto or a Windows interface label reported by module-interfaces.'
}
if ($command -in @('availability', 'availability-disable') -and $args.Count -gt 1 -and $args[1] -cne 'icmp') {
    throw 'Windows availability controls support ICMP probes.'
}

$project = $PSScriptRoot
$runtime = Join-Path $project 'kujo.exe'
if (!(Test-Path -LiteralPath $runtime -PathType Leaf)) {
    $runtime = (Get-Command kujo.exe -CommandType Application).Source
}
if ((& $runtime --version) -cne 'kujo 1.10.0' -or $LASTEXITCODE -ne 0) {
    throw 'The Windows preview requires Kujo 1.10.0.'
}

if ($command -eq 'config-validate') {
    $previousModulePath = $env:KUJO_MODULE_PATH
    $env:KUJO_MODULE_PATH = $project
    Push-Location -LiteralPath $project
    try {
        $validationArguments = @($args | Select-Object -Skip 1)
        & $runtime run --untrusted --allow-env-read src/config_validate.kujo -- config-validate @validationArguments
        $status = $LASTEXITCODE
    } finally {
        Pop-Location
        $env:KUJO_MODULE_PATH = $previousModulePath
    }
    exit $status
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

function Resolve-SensorFile([string] $Path, [switch] $Private) {
    $entry = Get-Item -LiteralPath ([IO.Path]::GetFullPath($Path, $caller)) -Force
    if ($entry -isnot [IO.FileInfo]) { throw 'Sensor credentials and TLS certificates must be regular files.' }
    if ($Private) {
        for ($parent = $entry.Directory; $null -ne $parent; $parent = $parent.Parent) { Assert-PlainPath $parent }
        Assert-OwnerOnly $entry
    }
    return $entry.FullName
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
function Get-WorkstationRun([IO.DirectoryInfo] $Ticket) {
    try {
        Assert-OwnerOnly $Ticket
        $record = [IO.FileInfo]::new((Join-Path $Ticket.FullName 'owner.json'))
        Assert-OwnerOnly $record
        $owner = Get-Content -LiteralPath $record.FullName -Raw | ConvertFrom-Json -AsHashtable
        $processId = 0
        if (![int]::TryParse([string]$owner['pid'], [ref]$processId) -or $processId -le 0) { return }
        $process = Get-Process -Id $processId -ErrorAction Stop
        if ($process.StartTime.ToUniversalTime().Ticks -ne $owner['birthTicks']) { return }
        return @{ ticket = $Ticket.FullName; process = $process; id = $processId }
    } catch {
        return
    }
}

if ($command -eq 'stop') {
    $requestedId = 0
    if ($args.Count -gt 2 -or ($args.Count -eq 2 -and
        ($args[1] -cnotmatch '^[1-9][0-9]*$' -or ![int]::TryParse($args[1], [ref]$requestedId)))) {
        '{"error":"use stop [PID]"}'
        exit 1
    }
    $runs = @(foreach ($ticket in $directory.EnumerateDirectories('.workstation-run.*')) {
        $run = Get-WorkstationRun $ticket
        if ($run -and ($requestedId -eq 0 -or $requestedId -eq $run.id)) { $run }
    })
    if (!$runs.Count) {
        '{"status":"not-running"}'
        exit 0
    }
    if ($runs.Count -gt 1) {
        @{error='multiple-workstations';pids=@($runs.ForEach({ $_.id }))} | ConvertTo-Json -Compress
        exit 1
    }
    $run = $runs[0]
    $request = Join-Path $run.ticket 'stop-request'
    try {
        [IO.File]::Open($request, [IO.FileMode]::CreateNew, [IO.FileAccess]::Write).Dispose()
    } catch [IO.IOException] {
        if ([IO.Directory]::Exists($run.ticket) -and ![IO.File]::Exists($request)) { throw }
    }
    $deadline = [Diagnostics.Stopwatch]::StartNew()
    while ([IO.Directory]::Exists($run.ticket) -and !$run.process.HasExited) {
        if ($deadline.Elapsed.TotalSeconds -ge 20) {
            '{"error":"stop-timeout"}'
            exit 1
        }
        Start-Sleep -Milliseconds 200
    }
    @{status='stopped';pid=$run.id} | ConvertTo-Json -Compress
    exit 0
}

$arguments = @($args)
switch ($command) {
    'sensor-enroll' { $arguments[5] = Resolve-SensorFile $arguments[5] -Private }
    'sensor-rotate' { $arguments[2] = Resolve-SensorFile $arguments[2] -Private }
    'sensor-listen' {
        $arguments[3] = Resolve-SensorFile $arguments[3]
        $arguments[4] = Resolve-SensorFile $arguments[4] -Private
    }
    'sensor-agent' {
        $arguments[4] = Resolve-SensorFile $arguments[4]
        $arguments[6] = Resolve-SensorFile $arguments[6] -Private
    }
}
$key = Join-Path $state 'dashboard-key'
if ($command -in @('auth-init', 'sensor-token-init')) {
    $destination = if ($command -eq 'auth-init') { $key } else { Join-Path $state 'sensor-token' }
    $text = [Convert]::ToHexString([Security.Cryptography.RandomNumberGenerator]::GetBytes(32)).ToLowerInvariant()
    $bytes = [Text.Encoding]::ASCII.GetBytes($text + "`n")
    $temporary = Join-Path $state ".key-$([Guid]::NewGuid().ToString('N'))"
    try {
        $file = [IO.File]::Open($temporary, [IO.FileMode]::CreateNew, [IO.FileAccess]::Write, [IO.FileShare]::None)
        try { $file.Write($bytes, 0, $bytes.Length) } finally { $file.Dispose() }
        [IO.File]::Move($temporary, $destination)
    } finally {
        [IO.File]::Delete($temporary)
    }
    Write-Output $destination
    exit 0
}

$boot = $null
if ($command -in @('start', 'dashboard', 'desktop-session')) {
    if (!$desktopSession -and !(Test-Path -LiteralPath $key -PathType Leaf)) { throw 'Run .\overwatch.ps1 auth-init first.' }
    $null = Initialize-PrivateDirectory (Join-Path $state 'request-spool')
}
if ($desktopSession) {
    $null = Initialize-PrivateDirectory (Join-Path $state 'desktop-webview')
}
if ($command -in @('start', 'collect', 'desktop-session')) {
    try {
        $system = Get-CimInstance -ClassName Win32_OperatingSystem -Property LastBootUpTime -OperationTimeoutSec 3
        $boot = $system.LastBootUpTime.ToUniversalTime().Ticks.ToString([Globalization.CultureInfo]::InvariantCulture)
    } catch {
        Write-Warning 'Windows boot time is unavailable. Throughput will be unsampled.'
    }
}
$settings = @{
    OVERWATCH_NATIVE_BOOT = $boot
    OVERWATCH_STATE = $state
    OVERWATCH_NATIVE_PLATFORM = 'windows-x64-preview'
    OVERWATCH_DESKTOP_KEY = $null
    OVERWATCH_DESKTOP_STOP_EVENT = $desktopStop
    OVERWATCH_DESKTOP_PARENT = $desktopParent
    OVERWATCH_WORKSTATION_REQUEST = $null
    KUJO_MODULE_PATH = $project
    KUJO_HTTP_SERVER_MAX_IN_FLIGHT = if ($env:OVERWATCH_DASHBOARD_MAX_IN_FLIGHT) { $env:OVERWATCH_DASHBOARD_MAX_IN_FLIGHT } else { '12' }
    KUJO_HTTP_SERVER_READ_TIMEOUT_MS = '4000'
}
if ($desktopSession) { $settings['OVERWATCH_STOP_FILE'] = $null }
if ($command -eq 'sensor-agent' -and !$env:KUJO_ALLOW_PRIVATE_NETWORK_DESTINATIONS) {
    $settings['KUJO_ALLOW_PRIVATE_NETWORK_DESTINATIONS'] = '1'
}
$previous = @{}
foreach ($name in $settings.Keys) {
    $previous[$name] = [Environment]::GetEnvironmentVariable($name)
    [Environment]::SetEnvironmentVariable($name, $settings[$name])
}
$workstationTicket = $null
Push-Location -LiteralPath $project
try {
    $permissions = @('--untrusted', '--allow-clock', '--allow-env-read', '--allow-database', '--allow-fs-read')
    if ($command -notin @('ai-external-preview', 'ai-external-approve')) {
        $permissions += '--allow-process-exec'
    }
    $dashboardArguments = @('run', '--scheduler-no-timeout') + $permissions +
        @('--allow-fs-write', '--allow-fs-delete', '--allow-net-server', 'src/server.kujo', '--')
    $collectorArguments = @('run', '--scheduler-no-timeout') + $permissions + @('src/collector.kujo', '--')
    if ($command -in @('start', 'desktop-session')) {
        $supervisor = Join-Path $project '.build/supervisor.exe'
        if (!(Test-Path -LiteralPath $supervisor -PathType Leaf)) { throw 'Run scripts/build-windows.ps1 first.' }
        # Set up WAL and finish migrations before the two children open the database.
        & $runtime run @permissions src/cli.kujo -- init | Out-Null
        if ($LASTEXITCODE -ne 0) { throw 'Could not initialize Overwatch storage before starting the services.' }
        if ($desktopSession) {
            $env:OVERWATCH_DESKTOP_KEY = $desktopKey
        } else {
            $workstationTicket = Join-Path $state ".workstation-run.$([Guid]::NewGuid().ToString('N'))"
            Initialize-PrivateDirectory $workstationTicket | Out-Null
            $owner = @{pid=$PID;birthTicks=(Get-Process -Id $PID).StartTime.ToUniversalTime().Ticks}
            [IO.File]::WriteAllText((Join-Path $workstationTicket '.owner.json'), ($owner | ConvertTo-Json -Compress))
            [IO.File]::Move((Join-Path $workstationTicket '.owner.json'), (Join-Path $workstationTicket 'owner.json'))
            $env:OVERWATCH_WORKSTATION_REQUEST = Join-Path $workstationTicket 'stop-request'
        }
        $stop = Join-Path $state ".collector-$([Guid]::NewGuid().ToString('N')).stop"
        & $supervisor $runtime $stop ($dashboardArguments -join ' ') ($collectorArguments -join ' ')
    } elseif ($command -eq 'dashboard') {
        & $runtime @dashboardArguments
    } elseif ($command -eq 'collect') {
        if ($args.Count -eq 2) {
            & $runtime @collectorArguments once
        } else {
            & $runtime @collectorArguments
        }
    } elseif ($command -eq 'sensor-agent') {
        $sensorArguments = $arguments[1..($arguments.Count - 1)]
        & $runtime run --scheduler-no-timeout @permissions --allow-net-client src/sensor_agent.kujo -- @sensorArguments
    } elseif ($command -eq 'sensor-listen') {
        $sensorArguments = $arguments[1..($arguments.Count - 1)]
        & $runtime run --scheduler-no-timeout @permissions --allow-net-server --allow-net-client src/sensor_receiver.kujo -- @sensorArguments
    } else {
        & $runtime run @permissions src/cli.kujo -- @arguments
    }
    $status = $LASTEXITCODE
} finally {
    if ($workstationTicket) {
        foreach ($name in @('owner.json', '.owner.json', 'stop-request')) {
            try { [IO.File]::Delete((Join-Path $workstationTicket $name)) } catch {}
        }
        try { [IO.Directory]::Delete($workstationTicket) } catch {}
    }
    Pop-Location
    foreach ($name in $previous.Keys) {
        [Environment]::SetEnvironmentVariable($name, $previous[$name])
    }
}
exit $status
