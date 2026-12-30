# Writing release notes

For people and AI agents. Two kinds of releases use this: PyApp-Template itself and an app made from
it. The text goes into the release on GitHub; the app's "Check for updates" shows it
too, so it has to make sense as plain text.

## Rules

- Say what changes for the reader, not which files or functions changed. One line per change.
- Start with what they must do. If there is nothing to do, say so.
- Use only the sections that have entries, in the order of the template below.
- Name settings, files and commands exactly, in backticks.
- Take the facts from the changelog (`DONT_CHANGE/CHANGELOG.md`, or the app's `CHANGELOG.md`): only the
  entries since the last release. Merge entries about the same thing; leave out tests, tooling and
  refactoring.
- No secrets, home folder paths, e-mail addresses or names of PCs.

## PyApp-Template release

Tag `vX.Y.Z`, title `PyApp-Template X.Y.Z`. Attach both files and `SHA256SUMS.txt`. GitHub shows the label
instead of the file name:

| File | Label | For |
| --- | --- | --- |
| `PyApp-Template-launcher-X.Y.Z.zip` | Update an existing app: only the DONT_CHANGE folder | Updating an existing app: only the `DONT_CHANGE` folder. `release.bat` builds it. |
| `PyApp-Template-X.Y.Z.zip` | New app: whole template | A new app: the whole template. GitHub's "Source code (zip)" has the same files. Make it from the release commit: `git archive --format=zip --prefix=PyApp-Template/ -o PyApp-Template-X.Y.Z.zip vX.Y.Z` |
| `SHA256SUMS.txt` | Checksums of both files | Checking a download. |

Put the release text into `pyapp_tools/maintain/zip_releases/RELEASE_NOTES-X.Y.Z.md`. `release.bat` ends with the
commands that make the draft with these files and labels, and the one that publishes it.

`update-launcher` accepts either file. Keep the block "Update an existing app" in **every** release, also
when nothing special has to be done: people often open just the newest release.

```markdown
<One or two sentences: what this release is about.>

## Update an existing app

1. Close the app and commit or back up your project.
2. Run `update-launcher` in `code/pyapp/Open Developer Tools Menu.cmd`. Without internet, pass the
   downloaded file: `update-launcher --zip PATH`.
   <Only in a major version: write `update-launcher --allow-major` here; without it, the tool refuses the update.>
3. Run `Setup - run first and after folder move.cmd`.

Your code, settings, packages and icons stay. The previous launcher is kept in
`code/pyapp/generated/backups`.

**To do by hand:** nothing. <Or: the exact steps, e.g. "Rename `old_name` to `new_name` in
`developer_settings.py`.">

## Breaking changes

- <Only in a major version: what stops working, and what to do instead.>

## New

- <What people can do now, and the setting that turns it on or off.>

## Changed

- <Behavior or defaults that differ. Name the old and the new default.>

## Fixed

- <The problem people saw, not its cause.>

## New app

Download `PyApp-Template-X.Y.Z.zip`, extract it and run
`Setup - run first and after folder move.cmd`.
```

## Release of an app

The tag must be newer than `app_version` in `developer_settings.py`: `check_for_app_updates`
compares the two. The developer tool `release-app` sets `app_version`, dates the changelog entry
and `CITATION.cff`, commits, tags the same number (`v1.2.0`) and shows a first release text. The steps:
[Release your app](../data/files/code/pyapp/MANUAL.md#release-your-app).

For apps using [versioned user state](../data/files/code/pyapp/README.md#versioned-user-state),
tell readers what will carry over. Installed settings stay with the stable app ID.
Portable users have their data in the app folder: `code/settings.py`, `code/pyapp/generated/app-data/`, `logs/`,
`crash logs/` and any folder of your own. `update-app` keeps all of it. By hand, they extract the ZIP over the
old folder and never delete that folder first. Call out schema migrations, layout resets and shortcut paths that require action.

```markdown
<One sentence: the most important change.>

**Update:** Right-click the app's taskbar button, choose **Check for updates** and answer `i` to install.
Your settings and files stay.

By hand: close the app, download **Source code (zip)** below, extract it over the old folder and run its Setup
file. Do not delete the old folder first: in portable mode it holds your settings, window layout and logs.

## New

- ...

## Fixed

- ...
```

An AI agent asked for release notes reads the changelog entries since the last tag
(`git log vX.Y.Z..HEAD --oneline` helps to find gaps), fills in the matching template and returns only
the Markdown. It does not publish the release unless asked to.
