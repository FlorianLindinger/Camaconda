# Launcher TODO

look at review

### Smart App Control

Keep Smart App Control separate from the usual SmartScreen warning in the test notes. Check
whether Explorer preserves the download mark on the extracted Setup file. If Setup fails, record
whether the block applies to Setup itself or to uv, Python or a package it starts.

-------------


remove unused files in root

Option for second script? Or just option for passing a specific arg to main.py and shortcuts for that and jumplist. mention possibiitly somewhere

splash screen in video
error handling in video
taskbar grouping
for no-tempalte have launcehr in taskbar however they would do it
for no-tempalte have also terminal whioch sees errror
write in video: "Crash log saved"
show jumplist. somehow all options
show tray minimihze? kind of not since showing in jumplist i guess
somehow browser after video?
new icon
-
what else choudl i add?

-------------


what to do: prompt to add missing settings? force add? force reset? prompt rest?
User settings (settings.py): no version either, but there is a gap. Existing files are never changed. If an app update adds a setting to default_settings.py, people with an older settings.py don't have it, and settings.new_name fails with an AttributeError. I'd fill missing names from default_settings.py when the app loads its settings, without touching the user's file.


The filling-in of missing user settings is in 2.1.0. When an app update adds a setting to default_settings.py, import settings now has it with its default value, even if the user's older settings.py doesn't name it. This also works in compiled apps and in worker processes, and the user's file isn't changed. It doesn't apply when main.py is run without the launcher.

If a setting was removed: nothing needs to be done. The old line in the user's file is ignored once your code stops reading it. For a rename, read the old name for a while so users keep their value, for example size = getattr(settings, "old_size", settings.size).

If a default changes quietly: users who already have a settings.py keep the old value, because their file holds a copy of every default. The launcher can't tell whether they chose that value or never touched it.

For most changes, that's fine: nobody's app changes unexpectedly. Mention the new default in your release notes.
If everyone must get the new value: use a new name for the setting. The filling-in then gives it to all users.
Possible later improvement: the launcher could remember which defaults it copied, then move only untouched values to the new default. I'd wait until you need that, because it would silently change how users' apps behave. It isn't in 2.1.0.


ask AI to review all prints that a user can see visually with a screenshot



- Desktop checks, section 3 of `docs/RELEASE_CHECKLIST.md`: real taskbar and tray, notifications, several monitors,
      browser terminal on a touchscreen. Skipped for 2.3.0 too.

-------------

## Manual validation

- uvx commands intuitive?
- check compiled 
- check dev menu
- check compield menu
- check full test
- check release.bat of template
- check release.bat of app
- check example_tests
- check readme
- check dev settings 
- check dev settings explanation
- check dev checklist
- go through manual process of testing,version bumping,pushing to main,building and releasing. Does the release checklöist make it idiot proof with all details of commands? 
- review developer chekclist. does it tell all steps. does it mention commoon seeting on dev_settings. does it make own tests and git release clear?
- Check that a real GitHub release above `app_version` produces one notification and
      clicking it opens the release page.
- Check second-start speed, the Logs/Settings/Edit main.py shortcuts, `change-python` and
      taskbar grouping when `main.py` fails.
- Pin the shortcut, crash the app and check it stays on the pin. Move the folder, run Setup
      and check the new pin.
- Crash silently while minimized and check whether `"to_front"` in `on_failure` restores it.
- Check crash paths with a terminal, with a custom GUI and without a GUI. Use small probe
      scripts to trigger specific errors.
- Ctrl+click a frame's `path:line` in Windows Terminal with `traceback_link_editor` configured.
      Open a log path containing ???.
- Review browser-terminal button labels, icons, order and touchpad resizing. Walk through the
      developer and launcher tools, including the Git report button.

### README coverage

- mention fully modfyable source code in readme title line
- Workflows and tools, missing-import package mapping, uv setup and fast Python changes.
- Why compilation is optional, including source review and editing, antivirus, startup time,
  size, licensing and Git sharing.
- Private Python and virtual environments, uv's shared cache, portable mode, and short
  launcher paths for deep Windows folders.
- License and Git rules included by default.
- Source-linked tracebacks, background launch, logs, crash reports and Stop.
- Desktop and Start Menu shortcuts, icons from one PNG, terminal success and failure
  titles and icons, and GUI taskbar grouping.
- Compatibility with restrictive company-managed Windows.
- System with GUI states that allow for app update

## Future

- Ask more current AI for AGENTS improvement
- Thoroughly review the entire repository for an upcoming release. Identify bugs, security risks, compatibility issues, outdated dependencies, code quality problems, and missing documentation or tests. Verify release readiness and suggest improvements to architecture, performance, maintainability, and usability. Prioritize findings by severity, reference relevant files and lines, and distinguish release blockers from optional improvements. Run available checks and tests, but do not modify any files. Put results into a review.local.md file.
