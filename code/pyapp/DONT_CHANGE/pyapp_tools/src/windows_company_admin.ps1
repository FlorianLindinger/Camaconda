# Runs as administrator in a disposable guest of test_company_windows.py: makes it a PC managed by a company.
param([Parameter(Mandatory)][string] $Proxy)
$ErrorActionPreference = 'Stop'
$in = '\\VBOXSVR\PyAppInput'
$out = '\\VBOXSVR\PyAppOutput'

function Set-Rules([string[]] $Programs) {
    # AppLocker's default rules: everyone may run what is in Windows and Program Files, administrators everything.
    # Scripts outside are refused, which also puts Windows PowerShell into its constrained language mode. Batch
    # files stay allowed, as in many companies: the launcher starts with one.
    function Rule($path, $sid) {
        "<FilePathRule Id='$([guid]::NewGuid())' Name='$path' Description='' UserOrGroupSid='$sid' Action='Allow'>" +
            "<Conditions><FilePathCondition Path='$path'/></Conditions></FilePathRule>"
    }
    function Collection($type, $paths) {
        $everyone = 'S-1-1-0'; $administrators = 'S-1-5-32-544'
        $rules = @('%WINDIR%\*', '%PROGRAMFILES%\*') + $paths | ForEach-Object { Rule $_ $everyone }
        "<RuleCollection Type='$type' EnforcementMode='Enabled'>$rules$(Rule '*' $administrators)</RuleCollection>"
    }
    $xml = "<AppLockerPolicy Version='1'>$(Collection 'Script' @('*.cmd', '*.bat'))"
    if ($Programs) { $xml += Collection 'Exe' $Programs }
    $file = Join-Path $env:TEMP 'policy.xml'
    Set-Content -LiteralPath $file -Value "$xml</AppLockerPolicy>"
    Set-AppLockerPolicy -XmlPolicy $file
    appidtel.exe start
    if ((Get-Service appidsvc).Status -ne 'Running') { sc.exe start appidsvc }
    # Without this task, which is off on a PC without a domain, Windows never enforces the rules.
    $task = @{ TaskPath = '\Microsoft\Windows\AppID\'; TaskName = 'PolicyConverter' }
    Enable-ScheduledTask @task | Out-Null
    Start-ScheduledTask @task
}

function Invoke-Step([string] $Name, [scriptblock] $Action) {
    try { & $Action *> "$out\$Name.log" } catch { "$_" >> "$out\$Name.log"; $Name = "$Name-failed" }
    Set-Content -LiteralPath "$out\$Name.done" -Value 1
}

Set-Content -LiteralPath "$out\admin.started" -Value 1
Invoke-Step 'managed' {
    Import-Certificate -FilePath "$in\ca.crt" -CertStoreLocation Cert:\LocalMachine\Root
    [Environment]::SetEnvironmentVariable('HTTPS_PROXY', "http://$Proxy", 'Machine')
    # Everything but this PC and its private network 10.x, where the proxy is.
    $internet = '0.0.0.0-9.255.255.255', '11.0.0.0-255.255.255.254', '::2-ffff:ffff:ffff:ffff:ffff:ffff:ffff:ffff'
    New-NetFirewallRule -DisplayName 'Only through the proxy' -Direction Outbound -Action Block -RemoteAddress $internet
    Set-Rules
}
while (!(Test-Path -LiteralPath "$out\programs.wanted")) { Start-Sleep -Seconds 1 }
Invoke-Step 'programs' { Set-Rules '%OSDRIVE%\Company Apps\*' }
