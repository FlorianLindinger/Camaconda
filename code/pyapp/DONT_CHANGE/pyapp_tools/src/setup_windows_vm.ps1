#Requires -Version 5.1
<#
.SYNOPSIS
Prepare the dedicated VirtualBox VM for PyApp's clean Windows tests.
.DESCRIPTION
Create provisions the VM and starts Windows Setup from an ISO you supply.
Guest configures the disposable Windows installation from elevated PowerShell inside the VM.
Snapshot verifies automatic sign-in, shuts down the guest and saves the test snapshot.
Create -Unattended does all three without anyone at the VM (about an hour).
-Windows10 makes a Windows 10 VM instead. Without -WindowsIso it downloads Microsoft's 90-day evaluation ISO.
#>
[CmdletBinding(DefaultParameterSetName = 'Create')]
param(
    [Parameter(ParameterSetName = 'Create')]
    [string] $WindowsIso,

    [Parameter(ParameterSetName = 'Create')]
    [Parameter(ParameterSetName = 'Snapshot')]
    [switch] $Windows10,

    # Folder for the new VM. Default: VirtualBox's own machine folder.
    [Parameter(ParameterSetName = 'Create')]
    [string] $VmFolder,

    [Parameter(Mandatory, ParameterSetName = 'Guest')]
    [switch] $Guest,

    [Parameter(Mandatory, ParameterSetName = 'Snapshot')]
    [switch] $Snapshot,

    [Parameter(ParameterSetName = 'Create')]
    [Parameter(ParameterSetName = 'Snapshot')]
    [ValidatePattern('^[a-zA-Z0-9][a-zA-Z0-9_-]*$')]
    [string] $VmName = $(if ($Windows10) { 'PyApp-Windows10' } else { 'PyApp-Windows11' }),

    [Parameter(ParameterSetName = 'Create')]
    [ValidateRange(4096, 65536)]
    [int] $MemoryMB = 4096,

    [Parameter(ParameterSetName = 'Create')]
    # Windows 10 stops while starting when it gets two processors beside Hyper-V (used by WSL).
    [ValidateRange(1, 32)]
    [int] $Processors = $(if ($Windows10) { 1 } else { 2 }),

    [Parameter(ParameterSetName = 'Create')]
    [switch] $NoStart,

    # Create: install Windows, the Guest Additions and the test account by itself, then save the snapshot.
    # Guest: the same steps' guest part, started by a task at boot; restarts into the test account.
    [Parameter(ParameterSetName = 'Create')]
    [Parameter(ParameterSetName = 'Guest')]
    [switch] $Unattended
)

$ErrorActionPreference = 'Stop'
# VBoxManage writes UTF-8; with the console's own code page the test account's name would not be recognized.
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
$account = 'J' + [char]0xFC + 'rgen Test'
$share = 'PyAppSetup'
$snapshotName = 'Automated-Testing'
# Microsoft's 90-day evaluations of Windows Enterprise. Windows 10 gets no newer one; Microsoft's link to
# Windows 11 always leads to the current one.
$downloadServer = 'https://software-static.download.prss.microsoft.com/'
$windows11Link = 'https://go.microsoft.com/fwlink/?LinkId=2382600'
$windows10Iso = 'https://software-static.download.prss.microsoft.com/dbazure/988969d5-f34g-4e03-ac9d-1f9786c66750/' +
    '19045.2006.220908-0225.22h2_release_svc_refresh_CLIENTENTERPRISEEVAL_OEMRET_x64FRE_en-us.iso'
# The installed system, the snapshot and one linked clone; the ISO comes on top.
$neededGB = 35

function Invoke-VirtualBox {
    & $vbox @args
    if ($LASTEXITCODE -ne 0) { throw "VBoxManage $($args[0]) failed (exit $LASTEXITCODE)." }
}

function New-Password {
    $random = [byte[]]::new(24)
    $generator = [Security.Cryptography.RandomNumberGenerator]::Create()
    try { $generator.GetBytes($random) } finally { $generator.Dispose() }
    return 'Aa9!' + [Convert]::ToBase64String($random)
}

function Wait-GuestAdditions {
    # A task at boot can start before the Guest Additions serve the shares.
    $deadline = (Get-Date).AddMinutes(10)
    while ((Get-Service VBoxService -ErrorAction SilentlyContinue).Status -ne 'Running' -or
           !(Test-Path -LiteralPath "\\VBOXSVR\$share")) {
        if ((Get-Date) -ge $deadline) { throw 'The Guest Additions did not start within 10 minutes.' }
        Start-Sleep -Seconds 5
    }
}

function Set-UnattendedGuest {
    # What README step 5 asks of a person: no first-run prompts and no update restarts during a test.
    $edge = 'HKLM:\SOFTWARE\Policies\Microsoft\Edge'
    New-Item -Path $edge -Force | Out-Null
    Set-ItemProperty -LiteralPath $edge -Name HideFirstRunExperience -Value 1 -Type DWord
    $updates = 'HKLM:\SOFTWARE\Policies\Microsoft\Windows\WindowsUpdate\AU'
    New-Item -Path $updates -Force | Out-Null
    Set-ItemProperty -LiteralPath $updates -Name NoAutoUpdate -Value 1 -Type DWord
    schtasks.exe /delete /tn PyAppSetup /f | Out-Null
    shutdown.exe /r /t 10 /c 'PyApp test VM: restarting into the test account'
}

function Test-FirmwareRunning {
    # Windows runs above 4 GB, VirtualBox's EFI firmware below.
    $registers = & $vbox debugvm $VmName getregisters rip
    return [bool] ("$registers" -match 'rip = 0x00000000[0-9a-f]{8}\b')
}

function Wait-TestAccount {
    # With Hyper-V active, a restart can hang in the firmware forever. Windows does not run there yet,
    # so switching the VM off and on again is safe.
    $deadline = (Get-Date).AddHours(3)
    $firmwareSince = $null
    $restarts = 0
    while ((Get-Date) -lt $deadline) {
        $signedIn = Invoke-VirtualBox guestproperty get $VmName /VirtualBox/GuestInfo/OS/LoggedInUsersList
        if ($signedIn -eq "Value: $account") { return }
        if (!(Test-FirmwareRunning)) {
            $firmwareSince = $null
        } elseif (!$firmwareSince) {
            $firmwareSince = Get-Date
        } elseif ((Get-Date) -ge $firmwareSince.AddMinutes(5)) {
            if ($restarts -ge 5) { throw "$VmName hung in its firmware again after $restarts restarts." }
            $restarts++
            Write-Host "$VmName hangs in its firmware; switching it off and on again ($restarts of 5)."
            Invoke-VirtualBox controlvm $VmName poweroff
            Start-Sleep -Seconds 5
            Invoke-VirtualBox startvm $VmName --type headless
            $firmwareSince = $null
        }
        Start-Sleep -Seconds 30
    }
    throw "$account did not sign in within 3 hours. Open $VmName in VirtualBox to see where the installation stopped."
}

function Save-TestSnapshot {
    $details = Invoke-VirtualBox showvminfo $VmName --machinereadable
    if ($details -match '^CurrentSnapshotUUID="[^"]+"') {
        $existing = Invoke-VirtualBox snapshot $VmName list --machinereadable
        if ($existing -match '^SnapshotName(?:-\d+)*="Automated-Testing"$') {
            throw 'Automated-Testing already exists. Rename it in VirtualBox to keep a backup before taking a new one.'
        }
    }
    $shares = @($details | Select-String '^SharedFolderNameMachineMapping\d+=')
    if ($shares.Count -ne 1 -or $shares[0].Line -notmatch '="PyAppSetup"$') {
        throw 'Expected the provisioning share PyAppSetup and no other permanent shares.'
    }
    $signedIn = Invoke-VirtualBox guestproperty get $VmName /VirtualBox/GuestInfo/OS/LoggedInUsersList
    if ($signedIn -ne "Value: $account") {
        throw "Boot the VM and wait for $account to sign in automatically before saving the snapshot."
    }
    # Through the Guest Additions: on a laptop the VM has a battery too, and Windows 10 ignores the power button.
    Invoke-VirtualBox controlvm $VmName shutdown --halt
    $deadline = (Get-Date).AddMinutes(3)
    do {
        Start-Sleep -Seconds 3
        $details = Invoke-VirtualBox showvminfo $VmName --machinereadable
    } until ('VMState="poweroff"' -in $details -or (Get-Date) -ge $deadline)
    if ('VMState="poweroff"' -notin $details) {
        throw 'Windows did not shut down. Finish any pending updates, then retry while the test account is signed in.'
    }
    # Every installation medium, wherever it is attached (the unattended install adds its own).
    foreach ($line in $details) {
        if ($line -match '^"(.+)-(\d+)-(\d+)"=".+\.v?iso"$') {
            Invoke-VirtualBox storageattach $VmName --storagectl $Matches[1] --port $Matches[2] --device $Matches[3] --type dvddrive --medium emptydrive
        }
    }
    Invoke-VirtualBox modifyvm $VmName --boot1 disk --boot2 none
    Invoke-VirtualBox sharedfolder remove $VmName --name $share
    try {
        Invoke-VirtualBox snapshot $VmName take $snapshotName --description 'Windows with Guest Additions and PyApp test startup'
    } catch {
        # Keep the provisioning share available for a retry if the snapshot could not be saved.
        $mapping = $details | Where-Object { $_ -match '^SharedFolderPathMachineMapping\d+=' } | Select-Object -First 1
        if ($mapping -match '^SharedFolderPathMachineMapping\d+="(.+)"$') {
            $bundle = $Matches[1].Replace('\\', '\')
            Invoke-VirtualBox sharedfolder add $VmName --name $share --hostpath $bundle --readonly --automount --auto-mount-point 'Z:'
        }
        throw
    }
    Write-Host "Run checks\single\test_clean_windows.bat --vm $VmName from pyapp_tools to verify both guests."
}

function Set-UpGuest {
    if ($Unattended) { Wait-GuestAdditions }
    $computer = Get-CimInstance Win32_ComputerSystem
    if ($computer.Model -ne 'VirtualBox' -or [Environment]::OSVersion.Version.Build -lt 17763) {
        throw 'Run -Guest inside the dedicated Windows 10 or 11 VirtualBox VM.'
    }
    $principal = [Security.Principal.WindowsPrincipal]::new([Security.Principal.WindowsIdentity]::GetCurrent())
    if (!$principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
        throw 'Open PowerShell as administrator in the test guest.'
    }
    $startupSource = Join-Path $PSScriptRoot 'windows_guest.bat'
    if (!(Test-Path -LiteralPath $startupSource -PathType Leaf)) {
        throw 'Copy setup_windows_vm.ps1 and windows_guest.bat into the same local guest folder first.'
    }
    if ((Get-Service VBoxService -ErrorAction SilentlyContinue).Status -ne 'Running') {
        throw 'Install Guest Additions and reboot. The VBoxService service must be running.'
    }

    $logonKey = 'HKLM:\SOFTWARE\Microsoft\Windows NT\CurrentVersion\Winlogon'
    $user = Get-LocalUser -Name $account -ErrorAction SilentlyContinue
    if ($user) {
        $logon = Get-ItemProperty -LiteralPath $logonKey
        if (!$user.Enabled -or $logon.DefaultUserName -ne $account -or $logon.AutoAdminLogon -ne '1') {
            throw 'The test account already exists without the expected automatic sign-in. Review it before retrying.'
        }
    } else {
        $password = New-Password
        $securePassword = ConvertTo-SecureString $password -AsPlainText -Force
        $user = New-LocalUser -Name $account -Password $securePassword -PasswordNeverExpires -Description 'Disposable PyApp test account'
        $users = Get-LocalGroup -SID 'S-1-5-32-545'
        if (!(Get-LocalGroupMember -Group $users | Where-Object SID -eq $user.SID)) {
            Add-LocalGroupMember -Group $users -Member $user
        }
        # The test account is disposable. Windows uses this password only inside this VM.
        Set-ItemProperty -LiteralPath $logonKey -Name DefaultUserName -Value $account
        Set-ItemProperty -LiteralPath $logonKey -Name DefaultDomainName -Value $env:COMPUTERNAME
        Set-ItemProperty -LiteralPath $logonKey -Name DefaultPassword -Value $password
        Remove-ItemProperty -LiteralPath $logonKey -Name AutoLogonCount -ErrorAction SilentlyContinue
        Set-ItemProperty -LiteralPath $logonKey -Name AutoAdminLogon -Value '1'
    }
    $admins = Get-LocalGroup -SID 'S-1-5-32-544'
    if (Get-LocalGroupMember -Group $admins | Where-Object SID -eq $user.SID) {
        throw 'The automated test account must be a standard user.'
    }
    $startup = [Environment]::GetFolderPath('CommonStartup')
    Copy-Item -LiteralPath $startupSource -Destination (Join-Path $startup 'windows_guest.bat') -Force
    powercfg.exe /change standby-timeout-ac 0
    if ($LASTEXITCODE -ne 0) { throw 'Could not change the guest sleep timeout.' }
    powercfg.exe /change monitor-timeout-ac 0
    if ($LASTEXITCODE -ne 0) { throw 'Could not change the guest display timeout.' }
    if ($Unattended) { Set-UnattendedGuest; return }
    Write-Host "Restart the VM, let $account sign in, and finish Edge's first-run prompts."
}

function Get-EvaluationIso([string] $Folder) {
    $curl = "$env:SystemRoot\System32\curl.exe"
    $address = $windows10Iso
    if (!$Windows10) {
        $address = "$(& $curl --silent --max-time 60 --output NUL --write-out '%{redirect_url}' $windows11Link)"
    }
    if (!$address.StartsWith($downloadServer) -or !$address.EndsWith('.iso')) {
        throw "Microsoft's link to the Windows 11 ISO does not work. Check the internet connection, or download an ISO from " +
            'https://www.microsoft.com/software-download/windows11 and pass it with -WindowsIso.'
    }
    $headers = & $curl --silent --head --max-time 60 $address
    $size = [long]($headers | Where-Object { $_ -match '^Content-Length:\s*(\d+)' } | ForEach-Object { $Matches[1] } | Select-Object -Last 1)
    if (!$size) { throw "Microsoft's server does not answer. Check the internet connection and run this again." }
    # Microsoft's own file name: a newer version does not continue an older download.
    $target = Join-Path $Folder ($address.Split('/')[-1])
    if ((Test-Path -LiteralPath $target) -and (Get-Item -LiteralPath $target).Length -eq $size) { return $target }
    Write-Host ('Downloading Windows ({0:N1} GB) from Microsoft to {1}' -f ($size / 1GB), $target)
    # -C - continues a download that was interrupted.
    & $curl --fail --retry 5 -C - --output $target $address | Out-Host
    if ($LASTEXITCODE -ne 0) {
        throw "The download failed (curl exit $LASTEXITCODE). Run this again to continue it, or pass -WindowsIso."
    }
    if ((Get-Item -LiteralPath $target).Length -ne $size) {
        throw "$target does not have the expected size. Delete it and run this again, or pass -WindowsIso."
    }
    return $target
}

if ($Guest) {
    Set-UpGuest
    return
}

$vbox = (Get-Command VBoxManage.exe -ErrorAction SilentlyContinue).Source
if (!$vbox) {
    $install = Get-ItemPropertyValue -Path 'HKLM:\SOFTWARE\Oracle\VirtualBox' -Name InstallDir -ErrorAction SilentlyContinue
    if ($install) { $vbox = Join-Path $install 'VBoxManage.exe' }
}
if (!$vbox -or !(Test-Path -LiteralPath $vbox -PathType Leaf)) {
    throw 'Install VirtualBox 7.2 on this Windows PC first.'
}

if ($Snapshot) {
    Save-TestSnapshot
    return
}

if ($WindowsIso) {
    $iso = (Get-Item -LiteralPath $WindowsIso).FullName
    if (!(Test-Path -LiteralPath $iso -PathType Leaf) -or [IO.Path]::GetExtension($iso) -ne '.iso') {
        throw 'Pass the path to a Windows x64 installation ISO.'
    }
}
$additions = Join-Path (Split-Path -Parent $vbox) 'VBoxGuestAdditions.iso'
if (!(Test-Path -LiteralPath $additions -PathType Leaf)) {
    throw 'The VirtualBox installation is missing VBoxGuestAdditions.iso.'
}
$guestStartup = Join-Path $PSScriptRoot 'windows_guest.bat'
if (!(Test-Path -LiteralPath $guestStartup -PathType Leaf)) {
    throw 'Run this script from the PyApp Template checkout.'
}
$listed = Invoke-VirtualBox list vms
if ($listed -match ('^"' + [regex]::Escape($VmName) + '"\s')) {
    throw "A VM named $VmName already exists. Choose a new name or continue with the existing VM."
}
if (!$VmFolder) {
    $machineFolder = Invoke-VirtualBox list systemproperties | Where-Object { $_ -match '^Default machine folder:\s+(.+)$' }
    if ($machineFolder -notmatch ':\s+(.+)$') { throw 'Could not read the machine folder from VirtualBox. Pass -VmFolder.' }
    $VmFolder = $Matches[1].Trim()
}
$VmFolder = (New-Item -ItemType Directory -Force -Path $VmFolder).FullName
$wantedGB = $neededGB
if (!$WindowsIso) { $wantedGB += 8 }
$freeGB = [math]::Floor(([IO.DriveInfo]::new([IO.Path]::GetPathRoot($VmFolder))).AvailableFreeSpace / 1GB)
if ($freeGB -lt $wantedGB) {
    throw "$VmName needs about $wantedGB GB, but $VmFolder has $freeGB GB free. Free some space or pass -VmFolder for another drive."
}
if (!$WindowsIso) { $iso = Get-EvaluationIso $VmFolder }
$ostype = if ($Windows10) { 'Windows10_64' } else { 'Windows11_64' }
Invoke-VirtualBox createvm --name $VmName --ostype $ostype --basefolder $VmFolder --register
$details = Invoke-VirtualBox showvminfo $VmName --machinereadable
$config = $details | Where-Object { $_ -match '^CfgFile=' }
if ($config -notmatch '^CfgFile="(.+)"$') { throw 'Could not locate the new VM configuration folder.' }
$ownFolder = Split-Path -Parent ($Matches[1].Replace('\\', '\'))
$disk = Join-Path $ownFolder "$VmName.vdi"
$bundle = Join-Path $ownFolder 'PyAppSetup'
New-Item -ItemType Directory -Path $bundle | Out-Null
$batchLauncher = Join-Path (Split-Path -Parent $PSScriptRoot) 'maintain\setup_windows_vm.bat'
Copy-Item -LiteralPath $PSCommandPath, $batchLauncher, $guestStartup -Destination $bundle
Invoke-VirtualBox modifyvm $VmName --memory $MemoryMB --cpus $Processors --vram 128 --firmware efi --tpm-type 2.0 --graphicscontroller vboxsvga --nic1 nat --boot1 disk --boot2 dvd
Invoke-VirtualBox modifynvram $VmName inituefivarstore
Invoke-VirtualBox modifynvram $VmName enrollmssignatures
Invoke-VirtualBox modifynvram $VmName enrollorclpk
Invoke-VirtualBox modifynvram $VmName secureboot --enable
Invoke-VirtualBox createmedium disk --filename $disk --size 65536 --format VDI
Invoke-VirtualBox storagectl $VmName --name SATA --add sata --portcount 3 --bootable on
Invoke-VirtualBox storageattach $VmName --storagectl SATA --port 0 --device 0 --type hdd --medium $disk
Invoke-VirtualBox sharedfolder add $VmName --name $share --hostpath $bundle --readonly --automount --auto-mount-point 'Z:'
if ($Unattended) {
    # VirtualBox attaches its own media to the empty drives.
    foreach ($port in 1, 2) {
        Invoke-VirtualBox storageattach $VmName --storagectl SATA --port $port --device 0 --type dvddrive --medium emptydrive
    }
    $index = 0
    foreach ($line in (Invoke-VirtualBox unattended detect "--iso=$iso" --machine-readable)) {
        if ($line -match '^ImageIndex(\d+)="Windows 1[01] Pro \(') { $index = $Matches[1]; break }
    }
    $template = @()
    if (!$index) {
        # An evaluation ISO has no Pro edition and stops at VirtualBox's empty product key
        # ("cannot find the Microsoft Software License Terms"): leave the key out of the answer file.
        $index = 1
        $source = Join-Path (Split-Path -Parent $vbox) 'UnattendedTemplates\win_nt6_unattended.xml'
        $text = [IO.File]::ReadAllText($source)
        $withoutKey = $text -replace '(?s)\s*<ProductKey>.*?</ProductKey>', ''
        if ($withoutKey -eq $text) { throw "No <ProductKey> in $source. This VirtualBox version needs a change here." }
        $answers = Join-Path $ownFolder 'answers-without-key.xml'
        [IO.File]::WriteAllText($answers, $withoutKey)
        $template = @("--script-template=$answers")
    }
    # The administrator account for maintaining the VM; its password stays in the VM's folder on this PC.
    $passwordFile = Join-Path $ownFolder 'tester-password.txt'
    Set-Content -LiteralPath $passwordFile -Value (New-Password) -Encoding ascii -NoNewline
    # Runs at the first sign-in, right after the Guest Additions; the shares work only after a restart,
    # so a task does the guest part at the next start. No quotes or spaces in its command: Windows
    # PowerShell 5.1 would split the argument at inner quotes.
    $guestScript = '@"%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe" -NoProfile -ExecutionPolicy Bypass ' +
        '-File "%~dp0setup_windows_vm.ps1" -Guest -Unattended'
    Set-Content -LiteralPath (Join-Path $bundle 'unattended.cmd') -Value $guestScript -Encoding ascii
    $guestPart = 'schtasks.exe /create /f /tn PyAppSetup /ru SYSTEM /sc onstart /delay 0001:00 /rl highest ' +
        '/tr \\VBOXSVR\PyAppSetup\unattended.cmd && shutdown.exe /r /t 30'
    Invoke-VirtualBox unattended install $VmName "--iso=$iso" --user=tester "--user-password-file=$passwordFile" `
        "--admin-password-file=$passwordFile" --full-user-name=tester `
        "--image-index=$index" @template --install-additions "--additions-iso=$additions" --locale=en_US --country=US `
        --time-zone=UTC --hostname=pyapp-test.local "--post-install-command=$guestPart" --start-vm=headless
    Write-Host "Installing Windows in $VmName without anyone at the VM. This takes about an hour; keep this window open."
    Wait-TestAccount
    Start-Sleep -Seconds 60  # let the sign-in finish before Windows shuts down
    Save-TestSnapshot
    if (!$WindowsIso) { Remove-Item -LiteralPath $iso }
    return
}
Invoke-VirtualBox storageattach $VmName --storagectl SATA --port 1 --device 0 --type dvddrive --medium $iso
Invoke-VirtualBox storageattach $VmName --storagectl SATA --port 2 --device 0 --type dvddrive --medium $additions
if (!$NoStart) { Invoke-VirtualBox startvm $VmName --type gui }
Write-Host 'Install Windows with a throwaway local administrator account, then install Guest Additions and reboot.'
Write-Host 'Copy the files from \\VBOXSVR\PyAppSetup to a local guest folder and run setup_windows_vm.bat -Guest there as administrator.'
