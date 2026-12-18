# Contributing to Camaconda

You can report a problem, test a camera or change the code. The simulated beam lets you
try the app and run the test suite without a camera.

## Report a problem or suggest a feature

Search the [existing issues](https://github.com/FlorianLindinger/Camaconda/issues) first.
Use **Advanced → Report a Problem or Request a Feature** in the app to include system
details, or [open an issue on GitHub](https://github.com/FlorianLindinger/Camaconda/issues/new?template=feedback.yml).

- For a bug, include the Camaconda version or commit, steps to reproduce it, what you
  expected and what happened. Mention whether you can reproduce it with the simulated beam.
- For a camera issue, include the model, driver or SDK version and relevant readings from
  **Advanced → Debug → Camera diagnostics**.
- For a feature request, describe the measurement you are trying to make and where the
  current workflow gets in the way.

Issues are public. Remove personal paths, camera serial numbers and private lab data from
reports, logs and screenshots before sharing them.

## Set up on Windows

1. Fork the repository, clone your fork and create a branch for your change.
2. Run `Setup - run first and after moving folder.cmd` from the repository root.
   Setup enables the Git hooks. The launcher uses Python 3.12 for camera SDK compatibility.
3. Start Camaconda and enable **Advanced → Debug → Debug: Simulated beam**.

See the [development guide](../code/README.md) for the code layout and package tools.
Launcher updates replace `code/pyapp/DONT_CHANGE/`. Send launcher changes to
[PyApp-Template](https://github.com/FlorianLindinger/PyApp-Template).

## Make and test a change

- For a bug fix, add a regression test in [code/tests](../code/tests/) that fails before
  the fix. For a measurement change, include a known input and the expected result with units.
- To add a camera, start with the [camera template](../code/cameras/template_company_series/README.md).
  Use a fake device or SDK for automated tests. Only mark a camera as tested on hardware
  after checking a real device. Use the [device test record](../code/cameras/README.md#device-test-record)
  to report the results.
- Describe changes that users will notice in the [changelog](../CHANGELOG.md).

Run the checks from the repository root in PowerShell.

```powershell
$env:PYAPP_ENTRYPOINT_NO_PAUSE = '1'
.\code\pyapp\DONT_CHANGE\B\run.bat dev check-ruff-pyrefly
.\code\pyapp\DONT_CHANGE\B\run.bat dev run-tests --suite smoke
```

Use `--suite all` for the full automatic suite. GitHub Actions also runs it on pull requests.

## Open a pull request

Target `main`. Explain what changed, link any related issue and list the checks you ran.
For camera changes, say which devices you tested and which checks used a simulator or
mock. For interface changes, a screenshot of the affected controls helps reviewers.
