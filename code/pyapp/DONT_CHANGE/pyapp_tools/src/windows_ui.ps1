# Invoked only by the disposable guest runner on its signed-in desktop.
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Windows.Forms,System.Drawing,UIAutomationClient,UIAutomationTypes
$element = [System.Windows.Automation.AutomationElement]
$scope = [System.Windows.Automation.TreeScope]
$window = [IntPtr][long]$env:PROBE_WINDOW
$action = $env:PROBE_ACTION
Add-Type -Namespace Probe -Name Native -MemberDefinition @'
[DllImport("user32.dll")] public static extern bool SetCursorPos(int x, int y);
[DllImport("user32.dll")] public static extern void mouse_event(uint flags, int x, int y, uint data, UIntPtr extra);
[DllImport("user32.dll", CharSet = CharSet.Unicode)] public static extern IntPtr FindWindowEx(IntPtr parent, IntPtr after, string name, string title);
'@

function Wait-Element([scriptblock]$Find, [int]$Seconds, [string]$What) {
    $deadline = (Get-Date).AddSeconds($Seconds)
    do {
        # Elements can disappear while they are being read.
        try { $result = & $Find } catch [System.Windows.Automation.ElementNotAvailableException] { $result = $null }
        if ($result) { return $result }
        Start-Sleep -Milliseconds 200
    } until ((Get-Date) -ge $deadline)
    throw "UI Automation did not find $What"
}

if ($window -ne [IntPtr]::Zero) {
    $target = $element::FromHandle($window)
    if ($target.Current.Name -ne 'PyApp-Template') { throw 'Unexpected UI Automation window' }
    if ($action -in 'example', 'jump-list') {
        $shell = New-Object -ComObject Shell.Application
        $link = $shell.Namespace($env:PROBE_PROJECT).ParseName('PyApp-Template (No-Terminal).lnk')
        $identity = $link.ExtendedProperty('System.AppUserModel.ID')
        if ($identity -notmatch '^pyapp-template\.[0-9a-f]{10}W$') { throw 'Unexpected taskbar identity' }
        Write-Output "Taskbar identity $identity"
    }
}
if ($action -eq 'browser') {
    $deadline = (Get-Date).AddSeconds(90)
    do {
        $browser = Get-Process msedge,chrome,firefox -ErrorAction SilentlyContinue |
            Where-Object { $_.MainWindowTitle -like '*PyApp-Template*' } | Select-Object -First 1
        if (!$browser) { Start-Sleep -Milliseconds 250 }
    } until ($browser -or (Get-Date) -ge $deadline)
    if (!$browser) { throw 'The browser terminal tab is missing' }
    $shell = New-Object -ComObject WScript.Shell
    if (!$shell.AppActivate($browser.Id)) {
        throw 'Could not activate the browser terminal window. Complete the default browser first-run setup as the VM test account.'
    }
    Start-Sleep -Milliseconds 500
}
if ($action -eq 'jump-list') {
    # Windows names the button after python.exe; its automation ID holds the shortcut's identity.
    $bar = $element::FromHandle([IntPtr][long]$env:PROBE_TASKBAR)
    $condition = [System.Windows.Automation.PropertyCondition]::new($element::AutomationIdProperty, "Appid: $identity")
    $button = Wait-Element { $bar.FindFirst($scope::Descendants, $condition) } 30 'the taskbar button'
    $area = $button.Current.BoundingRectangle
    [void][Probe.Native]::SetCursorPos([int]($area.X + $area.Width / 2), [int]($area.Y + $area.Height / 2))
    Start-Sleep -Milliseconds 300
    [Probe.Native]::mouse_event(8, 0, 0, 0, [UIntPtr]::Zero)   # right button down, then up
    [Probe.Native]::mouse_event(16, 0, 0, 0, [UIntPtr]::Zero)
    # The menu is no child of the desktop's root element; it is found from the focused entry upwards.
    $walker = [System.Windows.Automation.TreeWalker]::RawViewWalker
    $condition = [System.Windows.Automation.PropertyCondition]::new($element::NameProperty, 'Always on top (on/off)')
    $task = Wait-Element {
        $menu = $element::FocusedElement
        while ($menu -and $menu.Current.ClassName -ne 'Windows.UI.Core.CoreWindow') { $menu = $walker.GetParent($menu) }
        if ($menu) { $menu.FindFirst($scope::Descendants, $condition) }
    } 20 'the jump list entry'
    Start-Sleep -Milliseconds 500   # the opening animation
}
$toastButton = @{ 'crash-log-button' = 'Open crash log'; 'log-button' = 'Open log' }[$action]
if ($toastButton) {
    $condition = [System.Windows.Automation.AndCondition]::new(
        [System.Windows.Automation.PropertyCondition]::new($element::NameProperty, $toastButton),
        [System.Windows.Automation.PropertyCondition]::new($element::ControlTypeProperty, [System.Windows.Automation.ControlType]::Button))
    # Started from here: the notification leaves the screen a few seconds after it appears.
    Invoke-Item -LiteralPath (Join-Path $env:PROBE_PROJECT 'PyApp-Template (No-Terminal).lnk')
    $task = Wait-Element {
        $core = [IntPtr]::Zero
        while (($core = [Probe.Native]::FindWindowEx([IntPtr]::Zero, $core, 'Windows.UI.Core.CoreWindow', [NullString]::Value)) -ne [IntPtr]::Zero) {
            $found = $element::FromHandle($core).FindFirst($scope::Descendants, $condition)
            if ($found) { return $found }
        }
    } 60 "the notification button '$toastButton'"
    Start-Sleep -Milliseconds 1200   # it ignores clicks while the notification slides in
}
if ($action -eq 'extract') {
    # Explorer's own "Extract All", which copies the download mark to every file. 20: no progress window or questions.
    $shell = New-Object -ComObject Shell.Application
    $shell.Namespace($env:PROBE_PROJECT).CopyHere($shell.Namespace($env:PROBE_ARCHIVE).Items(), 20)
}
if ($action -eq 'notification') {
    $toast = $element::RootElement.FindFirst($scope::Descendants, [System.Windows.Automation.PropertyCondition]::new($element::NameProperty, 'PyApp desktop probe'))
    Write-Output "Notification visible to UI Automation $([bool]$toast)"
}
if ($action -eq 'package-recovery') {
    $label = 'PyApp missing package probe'
    $condition = [System.Windows.Automation.PropertyCondition]::new($element::NameProperty, $label)
    $deadline = (Get-Date).AddSeconds(90)
    do {
        $recovery = $element::RootElement.FindFirst($scope::Children, $condition)
        if (!$recovery) { Start-Sleep -Milliseconds 250 }
    } until ($recovery -or (Get-Date) -ge $deadline)
    if (!$recovery) { throw 'The missing-package console did not open' }
    $recovery.SetFocus()
}

$screen = [System.Windows.Forms.Screen]::PrimaryScreen.Bounds
$bitmap = [System.Drawing.Bitmap]::new($screen.Width, $screen.Height)
$graphics = [System.Drawing.Graphics]::FromImage($bitmap)
try {
    $graphics.CopyFromScreen($screen.Location, [System.Drawing.Point]::Empty, $screen.Size)
    $bitmap.Save($env:PROBE_IMAGE, [System.Drawing.Imaging.ImageFormat]::Png)
} finally {
    $graphics.Dispose()
    $bitmap.Dispose()
}
if ($action -eq 'package-recovery') {
    $focused = $element::FocusedElement
    if (!$focused -or $focused.Current.ProcessId -ne $recovery.Current.ProcessId) {
        throw 'Missing-package console lost keyboard focus'
    }
    [System.Windows.Forms.SendKeys]::SendWait('2{ENTER}')
}
if ($task) { $task.GetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern).Invoke() }
if ($action -eq 'browser') {
    if ($element::FocusedElement.Current.ProcessId -ne $browser.Id -and
        (Get-Process -Id $element::FocusedElement.Current.ProcessId).ProcessName -ne $browser.ProcessName) {
        throw 'Browser terminal lost focus'
    }
    [System.Windows.Forms.SendKeys]::SendWait('4826{ENTER}')
}
