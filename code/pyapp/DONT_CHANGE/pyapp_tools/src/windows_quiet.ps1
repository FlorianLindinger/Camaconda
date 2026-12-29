# Runs as the VM's administrator in a disposable guest of test_clean_windows.py, before the checks: ends and
# switches off the programs that work in the background there and disturbed the desktop checks.
$ErrorActionPreference = 'Continue'
$out = '\\VBOXSVR\PyAppOutput'
Set-Content -LiteralPath "$out\quiet.started" -Value 1

function Stop-Script([string] $Result) {
    # Complete under its final name, as the host waits for it.
    Set-Content -LiteralPath "$out\quiet.tmp" -Value $Result -Encoding utf8
    Move-Item -LiteralPath "$out\quiet.tmp" -Destination "$out\quiet.txt"
    exit
}

$principal = [Security.Principal.WindowsPrincipal]::new([Security.Principal.WindowsIdentity]::GetCurrent())
if (!$principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    Stop-Script 'Edge and OneDrive stay active: no administrator rights'
}
# Edge: no updates, no hidden start at sign-in and none after its last window closes.
Get-Service edgeupdate, edgeupdatem, MicrosoftEdgeElevationService -ErrorAction SilentlyContinue | ForEach-Object {
    Set-Service -Name $_.Name -StartupType Disabled
    Stop-Service -Name $_.Name -Force
}
$edge = 'HKLM:\SOFTWARE\Policies\Microsoft\Edge'
New-Item -Path $edge -Force -ErrorAction SilentlyContinue | Out-Null
Set-ItemProperty -LiteralPath $edge -Name HideFirstRunExperience -Value 1 -Type DWord
Set-ItemProperty -LiteralPath $edge -Name StartupBoostEnabled -Value 0 -Type DWord
Set-ItemProperty -LiteralPath $edge -Name BackgroundModeEnabled -Value 0 -Type DWord
$oneDrive = 'HKLM:\SOFTWARE\Policies\Microsoft\Windows\OneDrive'
New-Item -Path $oneDrive -Force -ErrorAction SilentlyContinue | Out-Null
Set-ItemProperty -LiteralPath $oneDrive -Name DisableFileSyncNGSC -Value 1 -Type DWord
Get-ScheduledTask -ErrorAction SilentlyContinue | Where-Object { $_.TaskName -match '^(MicrosoftEdgeUpdate|OneDrive)' } |
    Disable-ScheduledTask | Out-Null
$names = 'MicrosoftEdgeUpdate*', 'OneDrive*', 'msedge'
Get-Process -Name $names -ErrorAction SilentlyContinue | Stop-Process -Force
$deadline = (Get-Date).AddSeconds(30)
while (($left = Get-Process -Name $names -ErrorAction SilentlyContinue) -and (Get-Date) -lt $deadline) {
    Start-Sleep -Milliseconds 500
}
if ($left) {
    Stop-Script "Still running in the guest: $(($left.Name | Sort-Object -Unique) -join ', ')"
}
Stop-Script 'Edge and OneDrive no longer work in the background of the guest'
