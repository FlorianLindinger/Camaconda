#Requires -Version 5.1
<#
.SYNOPSIS
Prepare this PC for all launcher checks: programs, Linux in WSL and the Windows test VMs.
.DESCRIPTION
Looks at what is there, installs what is missing and says what only a person can do, with the steps.
Run it as often as needed: it continues where it stopped and changes nothing that is ready.
-Check only looks. -SkipVms leaves out the Windows VMs. -VmFolder puts new VMs on another drive.
#>
[CmdletBinding()]
param(
    [switch] $Check,
    [switch] $SkipVms,
    [string] $VmFolder
)

$ErrorActionPreference = 'Stop'
$env:WSL_UTF8 = '1'  # wsl.exe writes UTF-16 otherwise
$batch = 'setup_test_pc.bat'
$linux = 'Ubuntu'
$linuxTools = 'python3', 'gcc', 'patchelf', 'curl'
$wslMarker = Join-Path $env:TEMP 'pyapp-wsl-installed.txt'
# The VM setup checks the exact space; this is for the overview.
$vmGB = 43
$programs = @(
    @{ Name = 'Git'; Id = 'Git.Git'; Command = 'git.exe'; For = 'commits, releases and the Git tests'; Page = 'https://git-scm.com/download/win' }
    @{ Name = 'uv'; Id = 'astral-sh.uv'; Command = 'uv.exe'; For = 'the tests with real packages'; Page = 'https://docs.astral.sh/uv/getting-started/installation/' }
    @{ Name = 'Node.js'; Id = 'OpenJS.NodeJS.LTS'; Command = 'node.exe'; For = 'the browser page tests'; Page = 'https://nodejs.org/en/download' }
    @{ Name = 'VirtualBox'; Id = 'Oracle.VirtualBox'; Command = ''; For = 'the Windows VMs'; Page = 'https://www.virtualbox.org/wiki/Downloads' }
)
$vms = @(
    @{ Name = 'PyApp-Windows11'; Label = 'Windows 11 VM'; Arguments = @{} }
    @{ Name = 'PyApp-Windows10'; Label = 'Windows 10 VM'; Arguments = @{ Windows10 = $true } }
)

function Write-Part([string] $Label, [bool] $Ready, [string] $Detail) {
    if ($Ready) {
        Write-Host '  ready    ' -ForegroundColor Green -NoNewline
    } else {
        Write-Host '  missing  ' -ForegroundColor Yellow -NoNewline
    }
    Write-Host ('{0,-24} {1}' -f $Label, $Detail)
}

function Stop-ForPerson([string] $Reason, [string[]] $Steps) {
    # The only way this script ends early: what to do, in order, and that it can be run again.
    Write-Host ''
    Write-Host ' YOUR TURN ' -BackgroundColor Yellow -ForegroundColor Black -NoNewline
    Write-Host " $Reason"
    Write-Host ''
    $number = 0
    foreach ($step in $Steps + "Double-click $batch again. It continues here.") {
        $number++
        Write-Host "  $number. $step"
    }
    exit 2
}

function Update-Path {
    # Programs installed a moment ago are only on the PATH of new processes.
    $env:PATH = (@('Machine', 'User') | ForEach-Object { [Environment]::GetEnvironmentVariable('Path', $_) }) -join ';'
}

function Find-VirtualBox {
    $folder = (Get-ItemProperty -Path 'HKLM:\SOFTWARE\Oracle\VirtualBox' -ErrorAction SilentlyContinue).InstallDir
    if ($folder) { $tool = Join-Path $folder 'VBoxManage.exe' } else { $tool = '' }
    if ($tool -and (Test-Path -LiteralPath $tool)) { return $tool }
    return ''
}

function Test-Program($Program) {
    if ($Program.Command) { return [bool] (Get-Command $Program.Command -CommandType Application -ErrorAction SilentlyContinue) }
    return [bool] (Find-VirtualBox)
}

function Test-Virtualization {
    # Once Windows' own hypervisor runs, the processor no longer reports the firmware setting.
    if ((Get-CimInstance Win32_ComputerSystem).HypervisorPresent) { return $true }
    return [bool] (Get-CimInstance Win32_Processor | Select-Object -First 1).VirtualizationFirmwareEnabled
}

function Invoke-Linux([string] $Command) {
    # As root: installing packages then needs no Linux password.
    & wsl.exe --distribution $linux --user root --exec sh -c $Command | Out-Host
    return $LASTEXITCODE -eq 0
}

function Test-Linux {
    if (!(Get-Command wsl.exe -ErrorAction SilentlyContinue)) { return $false }
    # Says why when there is no Linux yet, which is no news here.
    $ErrorActionPreference = 'SilentlyContinue'
    & wsl.exe --distribution $linux --user root --exec true 2>$null | Out-Null
    return $LASTEXITCODE -eq 0
}

function Test-LinuxTools {
    return Invoke-Linux (($linuxTools | ForEach-Object { "command -v $_ >/dev/null" }) -join ' && ')
}

function Get-VmState([string] $Name) {
    $tool = Find-VirtualBox
    if (!$tool) { return 'missing' }
    $listed = & $tool list vms
    if (!($listed -match ('^"' + [regex]::Escape($Name) + '"\s'))) { return 'missing' }
    $ErrorActionPreference = 'SilentlyContinue'  # a VM without snapshots is reported as an error
    $snapshots = & $tool snapshot $Name list --machinereadable 2>$null
    if ($snapshots -match '^SnapshotName(?:-\d+)*="Automated-Testing"$') { return 'ready' }
    return 'unfinished'
}

function Install-Program($Program) {
    Write-Host "`nInstalling $($Program.Name), for $($Program.For) ..."
    if ($Program.Name -eq 'VirtualBox') { Write-Host 'The internet connection can stop for a few seconds meanwhile.' }
    winget.exe install --id $Program.Id --exact --source winget --accept-package-agreements --accept-source-agreements | Out-Host
    Update-Path
    if (Test-Program $Program) { return }
    Stop-ForPerson "$($Program.Name) could not be installed (see the message above)." @(
        "Open $($Program.Page)"
        "Download $($Program.Name) for Windows x64 and install it with its default options."
    )
}

function Install-Linux {
    $boot = (Get-CimInstance Win32_OperatingSystem).LastBootUpTime
    $restarted = (Test-Path -LiteralPath $wslMarker) -and (Get-Item -LiteralPath $wslMarker).LastWriteTime -lt $boot
    Write-Host "`nInstalling Linux ($linux in WSL), for the Linux tests ..."
    Write-Host 'Windows asks whether it may change this PC: choose Yes.'
    try {
        Start-Process wsl.exe -ArgumentList '--install', '--distribution', $linux, '--no-launch' -Verb RunAs -Wait
    } catch {
        Stop-ForPerson 'WSL was not installed, because the question was answered with No.' @(
            'When Windows asks whether Windows Subsystem for Linux may change this PC, choose Yes.'
        )
    }
    if (Test-Linux) { return }
    if (!$restarted) {
        Set-Content -LiteralPath $wslMarker -Value 'WSL was installed. Windows has to restart once.' -Encoding ascii
        Stop-ForPerson 'Windows has to restart once to finish WSL.' @(
            'Save your work in other programs.'
            'Choose Start > Power > Restart (not "Shut down": that does not finish the installation).'
        )
    }
    Stop-ForPerson "$linux is installed but does not start yet." @(
        "Open `"$linux`" from the Start menu."
        'If it asks for a user name and a password, choose any. They are only for Linux on this PC.'
        "Close the $linux window. If it showed an error instead, run `"wsl --update`" in a terminal and restart Windows."
    )
}

function Show-Overview {
    $ready = $true
    Write-Host "`nWhat the launcher's checks need on this PC:`n"
    $virtual = Test-Virtualization
    Write-Part 'Virtualization' $virtual 'a setting of the PC, for Linux and the VMs'
    $ready = $ready -and $virtual
    foreach ($program in $programs) {
        if ($SkipVms -and $program.Name -eq 'VirtualBox') { continue }
        $found = Test-Program $program
        Write-Part $program.Name $found "for $($program.For)"
        $ready = $ready -and $found
    }
    $found = (Test-Linux) -and (Test-LinuxTools)
    Write-Part "Linux ($linux in WSL)" $found "for the Linux tests, with $($linuxTools -join ', ')"
    $ready = $ready -and $found
    if (!$SkipVms) {
        foreach ($vm in $vms) {
            $state = Get-VmState $vm.Name
            $detail = switch ($state) {
                'ready' { $vm.Name }
                'unfinished' { "$($vm.Name) exists, but its setup did not finish" }
                'missing' { "$($vm.Name): needs about $vmGB GB of disk space and an hour" }
            }
            Write-Part $vm.Label ($state -eq 'ready') $detail
            $ready = $ready -and $state -eq 'ready'
        }
    }
    Write-Host ''
    return $ready
}

if ([Environment]::OSVersion.Version.Build -lt 19041) {
    Stop-ForPerson 'This Windows is too old for WSL 2.' @('Install all updates in Settings > Windows Update (Windows 10 2004 or newer, or Windows 11).')
}
Update-Path
if (Show-Overview) {
    Write-Host 'Everything is ready. Run checks\check_all.bat for all checks.' -ForegroundColor Green
    exit 0
}
if ($Check) { exit 1 }

if (!(Test-Virtualization)) {
    Stop-ForPerson 'Virtualization is switched off in this PC''s firmware (BIOS/UEFI).' @(
        'Write these steps down or open them on your phone: the PC restarts.'
        'Open Settings > System > Recovery and choose "Restart now" beside "Advanced startup".'
        'Choose Troubleshoot > Advanced options > UEFI Firmware Settings > Restart.'
        'Find "Intel Virtualization Technology" (or VT-x) or, on AMD, "SVM Mode". It is often under Advanced or CPU.'
        'Set it to Enabled, then save and exit (often F10).'
    )
}
Write-Host 'The missing parts are installed now. You have to:'
Write-Host '  - choose Yes whenever Windows asks whether a program may change this PC'
Write-Host '  - restart Windows once if Linux is missing (you are told when)'
if (!$SkipVms) { Write-Host '  - keep the PC on and plugged in: the VMs take about an hour each, without you' }
Write-Host ''
& choice.exe /C YN /N /M 'Install them now? [Y/N] '
if ($LASTEXITCODE -ne 1) { exit 1 }

$missing = @($programs | Where-Object { !($SkipVms -and $_.Name -eq 'VirtualBox') -and !(Test-Program $_) })
if ($missing -and !(Get-Command winget.exe -ErrorAction SilentlyContinue)) {
    Stop-ForPerson 'Windows'' installer tool winget is missing.' @(
        'Open the Microsoft Store and search for "App Installer" (by Microsoft).'
        'Install or update it.'
    )
}
foreach ($program in $missing) { Install-Program $program }
if (!(Test-Linux)) { Install-Linux }
if (Test-Path -LiteralPath $wslMarker) { Remove-Item -LiteralPath $wslMarker }
if (!(Test-LinuxTools)) {
    Write-Host "`nInstalling $($linuxTools -join ', ') in Linux ..."
    $null = Invoke-Linux "apt-get update -q && apt-get install -y -q $linuxTools"
    if (!(Test-LinuxTools)) {
        Stop-ForPerson 'The Linux programs could not be installed (see the message above).' @(
            "Open `"$linux`" from the Start menu."
            "Run: sudo apt-get update && sudo apt-get install -y $linuxTools"
        )
    }
}
if (!$SkipVms) {
    foreach ($vm in $vms) {
        $state = Get-VmState $vm.Name
        if ($state -eq 'ready') { continue }
        if ($state -eq 'unfinished') {
            Stop-ForPerson "The setup of $($vm.Name) did not finish last time." @(
                'If another window is still setting it up, wait until that one is done and skip the other steps.'
                'If you installed Windows in it yourself, only its snapshot is missing: run setup_windows_vm.bat, choice 3.'
                'Otherwise open VirtualBox.'
                "Right-click $($vm.Name) and choose Remove > Delete all files. If it runs, power it off first."
            )
        }
        Write-Host "`nCreating the $($vm.Label) ..."
        $arguments = $vm.Arguments + @{ Unattended = $true }
        if ($VmFolder) { $arguments.VmFolder = $VmFolder }
        try {
            & (Join-Path $PSScriptRoot 'setup_windows_vm.ps1') @arguments
        } catch {
            Stop-ForPerson "The $($vm.Label) was not created." @(
                "Solve this: $($_.Exception.Message)"
                "To use another drive, open a terminal in this folder and run: .\$batch -VmFolder `"E:\VMs`""
            )
        }
    }
}
if (!(Show-Overview)) { exit 1 }
Write-Host 'Everything is ready. Run checks\check_all.bat for all checks.' -ForegroundColor Green
exit 0
