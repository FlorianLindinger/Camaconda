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
[DllImport("user32.dll")] public static extern void keybd_event(byte key, byte scan, uint flags, UIntPtr extra);
[DllImport("user32.dll", CharSet = CharSet.Unicode)] public static extern IntPtr FindWindowEx(IntPtr parent, IntPtr after, string name, string title);
[DllImport("dwmapi.dll")] public static extern int DwmGetWindowAttribute(IntPtr window, int attribute, out int value, int size);
'@
Add-Type -ReferencedAssemblies Accessibility,WindowsBase -TypeDefinition @'
using System;
using System.Collections.Generic;
using System.Runtime.InteropServices;
using System.Text.RegularExpressions;
using System.Windows;
using Accessibility;
namespace Probe {
    public static class Taskbar {
        [DllImport("oleacc.dll", PreserveSig = false)]
        static extern void AccessibleObjectFromWindow(IntPtr window, uint item, ref Guid type, [MarshalAs(UnmanagedType.Interface)] out object found);
        [DllImport("oleacc.dll", PreserveSig = false)]
        static extern void AccessibleChildren(IAccessible parent, int start, int count, [Out] object[] children, out int found);

        // A group lists the same area once per window, and some buttons have an empty duplicate.
        public static Rect[] Buttons(IntPtr list, string pattern) {
            Guid type = typeof(IAccessible).GUID;
            object found;
            AccessibleObjectFromWindow(list, 0xFFFFFFFC, ref type, out found);
            IAccessible bar = (IAccessible)found;
            object[] children = new object[bar.accChildCount];
            int count;
            AccessibleChildren(bar, 0, children.Length, children, out count);
            List<Rect> areas = new List<Rect>();
            for (int i = 0; i < count; i++) {
                IAccessible item = children[i] as IAccessible;
                object id = item == null ? children[i] : 0;
                item = item ?? bar;
                if (!Regex.IsMatch(item.get_accName(id) ?? "", pattern)) continue;
                int x, y, width, height;
                item.accLocation(out x, out y, out width, out height, id);
                Rect area = new Rect(x, y, width, height);
                if (width > 0 && !areas.Contains(area)) areas.Add(area);
            }
            return areas.ToArray();
        }
    }
}
'@

function Wait-Element([scriptblock]$Find, [int]$Seconds, [string]$What) {
    $deadline = (Get-Date).AddSeconds($Seconds)
    do {
        # Elements can disappear while they are being read, and a busy window may not answer in time.
        try { $result = & $Find } catch [System.Windows.Automation.ElementNotAvailableException],
            [System.Runtime.InteropServices.COMException] { $result = $null }
        if ($result) { return $result }
        Start-Sleep -Milliseconds 200
    } until ((Get-Date) -ge $deadline)
    throw "UI Automation did not find $What"
}

function Wait-NotificationArea([scriptblock]$Locate, [int]$Seconds, [string]$What) {
    # The area of a notification part that can be clicked. It can have an area for a moment and lose it again
    # before it is really on the screen, and it ignores clicks while the notification slides in.
    return Wait-Element {
        $part = @(& $Locate)[0]
        if ($part -and !$part.Current.BoundingRectangle.IsEmpty) {
            Start-Sleep -Milliseconds 1200
            $settled = $part.Current.BoundingRectangle
            if (!$settled.IsEmpty) { $settled }
        }
    } $Seconds $What
}

function Get-Identity([string]$Shortcut, [string]$Mode) {
    $shell = New-Object -ComObject Shell.Application
    $identity = $shell.Namespace($env:PROBE_PROJECT).ParseName($Shortcut).ExtendedProperty('System.AppUserModel.ID')
    if ($identity -notmatch "^pyapp-template\.[0-9a-f]{10}$Mode`$") { throw "Unexpected taskbar identity $identity" }
    Write-Output "Taskbar identity $identity" | Out-Host
    return $identity
}

function Get-TaskbarButton([string]$Identity, [string]$Shortcut) {
    # Returns the area of every button of the app.
    $bar = $element::FromHandle([IntPtr][long]$env:PROBE_TASKBAR)
    # Windows 11 names the button after python.exe; its automation ID holds the shortcut's identity.
    $condition = [System.Windows.Automation.PropertyCondition]::new($element::AutomationIdProperty, "Appid: $Identity")
    $list = [IntPtr][long]$env:PROBE_TASKBAR
    foreach ($class in 'ReBarWindow32', 'MSTaskSwWClass', 'MSTaskListWClass') {
        $list = [Probe.Native]::FindWindowEx($list, [IntPtr]::Zero, $class, [NullString]::Value)
    }
    $buttons = Wait-Element {
        if ([Environment]::OSVersion.Version.Build -ge 22000) {
            $bar.FindAll($scope::Descendants, $condition) | ForEach-Object { $_.Current.BoundingRectangle }
        } else {
            # UI Automation sees no buttons in the Windows 10 taskbar. The older interface only has their names:
            # the shortcut's, "(2)" if an icon with this name is pinned already, and the number of windows.
            [Probe.Taskbar]::Buttons($list, '^' + [regex]::Escape($Shortcut) + '( \(\d+\))? - ')
        }
    } 30 'the taskbar button'
    return @($buttons)
}

function Invoke-Click([double]$X, [double]$Y, [switch]$Right) {
    [void][Probe.Native]::SetCursorPos([int]$X, [int]$Y)
    Start-Sleep -Milliseconds 300
    $down = if ($Right) { 8 } else { 2 }
    [Probe.Native]::mouse_event($down, 0, 0, 0, [UIntPtr]::Zero)
    [Probe.Native]::mouse_event($down * 2, 0, 0, 0, [UIntPtr]::Zero)
}

function Open-TaskbarMenu($Area, [string]$Entry) {
    Invoke-Click ($Area.X + $Area.Width / 2) ($Area.Y + $Area.Height / 2) -Right
    # The menu is no child of the desktop's root element; it is found from the focused entry upwards.
    $walker = [System.Windows.Automation.TreeWalker]::RawViewWalker
    $condition = [System.Windows.Automation.PropertyCondition]::new($element::NameProperty, $Entry)
    $found = Wait-Element {
        $menu = $element::FocusedElement
        while ($menu -and $menu.Current.ClassName -ne 'Windows.UI.Core.CoreWindow') { $menu = $walker.GetParent($menu) }
        if ($menu) { $menu.FindFirst($scope::Descendants, $condition) }
    } 20 "the taskbar menu entry '$Entry'"
    Start-Sleep -Milliseconds 500   # the opening animation
    return $found
}

function Get-ShownCoreWindow {
    # The windows of Start, Search and notifications that are on the screen. Windows suspends the programs of
    # the hidden ones, and UI Automation can then block for over a minute: longer than a notification stays.
    $core = [IntPtr]::Zero
    while (($core = [Probe.Native]::FindWindowEx([IntPtr]::Zero, $core, 'Windows.UI.Core.CoreWindow', [NullString]::Value)) -ne [IntPtr]::Zero) {
        $cloaked = 0
        [void][Probe.Native]::DwmGetWindowAttribute($core, 14, [ref]$cloaked, 4)   # DWMWA_CLOAKED
        if (!$cloaked) { $element::FromHandle($core) }
    }
}

function Find-InNotifications($Condition) {
    foreach ($shown in Get-ShownCoreWindow) {
        $found = $shown.FindFirst($scope::Descendants, $Condition)
        if ($found) { return $found }
    }
}

function Save-Notifications {
    # What Windows got from the app: texts, links and buttons. A clicked notification is no longer listed.
    [Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType=WindowsRuntime] > $null
    [Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom.XmlDocument, ContentType=WindowsRuntime] > $null
    $found = foreach ($id in $env:PROBE_APP_IDS.Split('|')) {
        foreach ($toast in [Windows.UI.Notifications.ToastNotificationManager]::History.GetHistory($id)) {
            $toast.Content.GetXml()
        }
    }
    [IO.File]::WriteAllText($env:PROBE_NOTIFICATIONS, "<notifications>$found</notifications>")
}

if ($window -ne [IntPtr]::Zero) {
    $target = $element::FromHandle($window)
    if ($target.Current.Name -ne 'PyApp-Template') { throw 'Unexpected UI Automation window' }
    if ($action -in 'example', 'jump-list') {
        $identity = Get-Identity 'PyApp-Template (No-Terminal).lnk' 'W'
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
    $task = Open-TaskbarMenu @(Get-TaskbarButton $identity 'PyApp-Template (No-Terminal)')[0] 'Always on top (on/off)'
}
if ($action -in 'pin', 'pinned-crash') {
    $buttons = @(Get-TaskbarButton (Get-Identity 'PyApp-Template.lnk' '') 'PyApp-Template')
    if ($buttons.Count -ne 1) { throw "The app has $($buttons.Count) taskbar buttons instead of one" }
    if ($action -eq 'pin') { $task = Open-TaskbarMenu $buttons[0] 'Pin to taskbar' }
}
if ($action -eq 'terminal-link') {
    $condition = [System.Windows.Automation.PropertyCondition]::new($element::ClassNameProperty, 'CASCADIA_HOSTING_WINDOW_CLASS')
    $terminal = Wait-Element {
        $element::RootElement.FindAll($scope::Children, $condition) |
            Where-Object { $_.Current.Name.Contains('[Failure]') } | Select-Object -First 1
    } 30 'the crashed app in Windows Terminal'
    $terminal.GetCurrentPattern([System.Windows.Automation.TransformPattern]::Pattern).Move(0, 0)   # all of it on the screen
    $condition = [System.Windows.Automation.PropertyCondition]::new($element::ClassNameProperty, 'TermControl')
    $control = Wait-Element { $terminal.FindFirst($scope::Descendants, $condition) } 30 'the terminal text'
    $text = $control.GetCurrentPattern([System.Windows.Automation.TextPattern]::Pattern).DocumentRange
    $found = Wait-Element { $text.FindText($env:PROBE_TEXT, $true, $false) } 30 "'$env:PROBE_TEXT' in the terminal"
    $found.ScrollIntoView($false)
    Start-Sleep -Milliseconds 500
    $area = $found.GetBoundingRectangles()[0]
    $control.SetFocus()
}
$toastButton = @{ 'log-button' = 'Open log' }[$action]
if ($toastButton) {
    $condition = [System.Windows.Automation.AndCondition]::new(
        [System.Windows.Automation.PropertyCondition]::new($element::NameProperty, $toastButton),
        [System.Windows.Automation.PropertyCondition]::new($element::ControlTypeProperty, [System.Windows.Automation.ControlType]::Button))
    # Started from here: the notification leaves the screen a few seconds after it appears.
    $started = Get-Date
    Invoke-Item -LiteralPath (Join-Path $env:PROBE_PROJECT 'PyApp-Template (No-Terminal).lnk')
    # Waited for separately: right after the browser check, a slow guest can take most of a minute to start the app.
    [void](Wait-Element {
        Get-ChildItem -LiteralPath (Join-Path $env:PROBE_PROJECT 'crash logs') -Filter '*.txt' -ErrorAction SilentlyContinue |
            Where-Object { $_.LastWriteTime -ge $started } | Select-Object -First 1
    } 60 'the crash log of the started app')
    Write-Output "Crash log written after $([int]((Get-Date) - $started).TotalSeconds) s" | Out-Host
    $area = Wait-NotificationArea { Find-InNotifications $condition } 60 "the notification button '$toastButton'"
}
if ($action -eq 'update-notification') {
    $walker = [System.Windows.Automation.TreeWalker]::RawViewWalker
    $texts = [System.Windows.Automation.PropertyCondition]::new($element::ControlTypeProperty, [System.Windows.Automation.ControlType]::Text)
    $area = Wait-NotificationArea {
        foreach ($shown in Get-ShownCoreWindow) {
            $shown.FindAll($scope::Descendants, $texts) |
                Where-Object { $_.Current.Name -like "*$env:PROBE_TEXT*" -and !$_.Current.BoundingRectangle.IsEmpty } | Select-Object -First 1
        }
    } 90 "the notification '$env:PROBE_TEXT'"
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
# Windows 10 refuses InvokePattern on notifications, so click like a person.
if ($toastButton -or $action -eq 'update-notification') {
    Save-Notifications
    Invoke-Click ($area.X + $area.Width / 2) ($area.Y + $area.Height / 2)
}
if ($action -eq 'terminal-link') {
    # The terminal only knows a link after the mouse has moved over it.
    [void][Probe.Native]::SetCursorPos([int]($area.X + 2), [int]($area.Y + $area.Height / 2))
    Start-Sleep -Seconds 1
    [Probe.Native]::keybd_event(0x11, 0x1D, 0, [UIntPtr]::Zero)   # Ctrl down, then up after the click
    try {
        Start-Sleep -Milliseconds 500
        Invoke-Click ($area.X + $area.Width / 2) ($area.Y + $area.Height / 2)
        Start-Sleep -Milliseconds 500
    } finally {
        [Probe.Native]::keybd_event(0x11, 0x1D, 2, [UIntPtr]::Zero)
    }
    # Newer versions ask first, unless the address type is in their setting safeUriSchemes.
    $condition = [System.Windows.Automation.PropertyCondition]::new($element::NameProperty, 'Open anyway')
    $deadline = (Get-Date).AddSeconds(3)
    do {
        Start-Sleep -Milliseconds 500   # also the opening animation
        $open = $terminal.FindFirst($scope::Descendants, $condition)
    } until ($open -or (Get-Date) -ge $deadline)
    if ($open) { $open.GetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern).Invoke() }
}
if ($action -eq 'browser') {
    if ($element::FocusedElement.Current.ProcessId -ne $browser.Id -and
        (Get-Process -Id $element::FocusedElement.Current.ProcessId).ProcessName -ne $browser.ProcessName) {
        throw 'Browser terminal lost focus'
    }
    [System.Windows.Forms.SendKeys]::SendWait('4826{ENTER}')
}
