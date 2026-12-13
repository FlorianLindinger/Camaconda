# PyApp Template — General framework recommendations

Having reviewed the current [PyApp Template](README.md) at revision `54f7931e` and compared it with Camaconda, I would focus its development on making it a **reliable application runtime for long-running, hardware-dependent and scientific Python applications**.

Camaconda is an excellent example of an application that exposes limitations which are less apparent in ordinary Python scripts.

The template already handles installation, dependency management, launching, logging, crash reporting and Windows integration extensively. Its largest remaining opportunity is improving the interaction between the running application and the launcher.

**No files were modified.**

---

# 1. What the framework already does well

I would preserve these existing design decisions.

| Capability | Assessment |
|---|---|
| Automatic Python and uv installation | Excellent foundation |
| Reproducible environments through `uv.lock` | Very valuable |
| Application-level `pyapp_api` | Correct architectural direction |
| Running without the launcher | Particularly important for development |
| Separate watchdog process | Valuable for native interpreter crashes |
| Automatic crash reports | More comprehensive than typical Python applications |
| Optional package installation at runtime | Particularly useful for hardware applications |
| Self-contained deployment | Important for laboratory computers |
| Launcher update mechanism | Good separation between template and application |
| Standard-library-only launcher | Worth preserving |
| Git hooks and developer tools | Extensive existing functionality |

I would avoid adding another layer of infrastructure unless it solves a problem that multiple applications encounter.

---

# 2. Most important framework improvements

## 1. Support graceful shutdown of long-running operations

**Impact: High · Effort: Medium**

This is my highest-priority recommendation.

### Current situation

The template provides:

```python
pyapp_api.on_stop(callback)
```

And:

```python
stop_timeout_seconds = 3
```

The callback documentation explicitly states that cleanup time is limited. For several stop paths, callbacks run after `main.py` has ended.

See:

- [app_api.py:176](code/pyapp/DONT_CHANGE/app_api.py#L176)
- [developer_settings.py:405](code/pyapp/developer_settings.py#L405)

Three seconds can be sufficient for a simple script. An application like Camaconda might need to:

- Finish writing hundreds of queued frames.
- Finalize a TIFF or MP4 recording.
- Flush measurement logs.
- Save GUI settings.
- Release camera hardware.
- Shut down worker processes.

Forced termination during these operations can damage output files.

### Recommendation

Introduce a cooperative shutdown mechanism that informs the launcher that cleanup is actively progressing.

For example, a **proposed API**:

```python
def shutdown():
    pyapp_api.set_shutdown_status("Finishing recording…")

    recorder.stop()
    camera.close()

    pyapp_api.shutdown_complete()


pyapp_api.on_shutdown_requested(shutdown)
```

Alternatively, provide an operation context:

```python
with pyapp_api.operation("Recording", shutdown_timeout=30):
    record_video()
```

The watchdog could display:

```text
Camaconda is finishing an operation.

Finalizing recording…
183 of 240 frames written

[Wait]    [Force stop]
```

Provide a bounded maximum timeout so a genuinely frozen application cannot block termination indefinitely.

Keep Windows shutdown and sign-out handling separate because the launcher cannot guarantee extended cleanup time in those situations.

### Location

- `app_api.py`
- `scripts/app_api_support.py`
- `scripts/runtime/bg_watchdog.py`
- `scripts/runtime/script_wrapper.py`
- Instance registry and stop handling
- `developer_settings.py`

### Trade-offs

Additional communication between application and watchdog. Careful handling of callbacks, thread ownership and genuinely unresponsive applications is required.

---

## 2. Introduce persistent optional packages per installation

**Impact: High · Effort: Medium–High**

### Current situation

The existing runtime package API supports two modes.

```python
pyapp_api.add_packages("pypylon", permanent=True)
```

Records packages in the project's package configuration and lock file.

```python
pyapp_api.add_packages("pypylon", permanent=False)
```

Installs packages locally until an exact synchronization removes them.

Camaconda uses the second option for optional camera support.

This exposes a missing third use case.

### The missing use case

Suppose I distribute Camaconda to three laboratories.

| Computer | Hardware | Required optional package |
|---|---|---|
| A | Basler | `pypylon` |
| B | FLIR Blackfly | `PySpin` |
| C | Allied Vision | `vmbpy` |

Each installation should remember its own optional packages.

They should survive:

- Environment recreation.
- Dependency synchronization.
- Compatible Python updates.
- Launcher updates.
- Application updates.

They should remain independent of the project's tracked dependency configuration.

### Recommendation

Add three explicit installation scopes.

| Scope | Behavior |
|---|---|
| `project` | Recorded in developer settings and project lock |
| `local` | Remembered for this installation only |
| `temporary` | Installed until exact synchronization |

Proposed API:

```python
pyapp_api.install_packages(
    "pypylon",
    scope="local",
)
```

Store local requirements somewhere such as:

```text
code/pyapp/generated/
    local_packages.json
```

Example:

```json
{
    "packages": [
        "pypylon",
        "vmbpy"
    ]
}
```

The launcher would reconcile these packages after synchronizing the main environment.

For vendor wheels, retain a reference to the original wheel and explain when a Python upgrade makes it incompatible.

### Location

- [app_api.py:646](code/pyapp/DONT_CHANGE/app_api.py#L646)
- [app_api_support.py:501](code/pyapp/DONT_CHANGE/scripts/app_api_support.py#L501)
- `scripts/env/venv.py`
- Dependency synchronization tools
- Developer status command

### Trade-offs

Locally installed packages introduce variations between installations.

The implementation should prevent optional dependencies from silently replacing incompatible locked core dependencies and include local packages in diagnostics.

**This would benefit many applications beyond Camaconda.**

---

## 3. Provide a structured runtime information API

**Impact: High · Effort: Low–Medium**

### Current situation

The launcher already exposes information through environment variables:

```python
os.environ.get("PROGRAM_NAME")
os.environ.get("APP_VERSION")
os.environ.get("LOG_PATH")
```

There are also individual helper functions and internal mechanisms for collecting issue-report information.

However, applications lack a convenient public interface for retrieving all relevant runtime information.

Camaconda currently obtains some information independently. Its feedback implementation attempts to read the installed distribution version, which can return `"not installed"` when running directly from the repository.

### Recommendation

Expose a single public runtime information interface.

Proposed API:

```python
info = pyapp_api.runtime_info()

print(info.app_name)
print(info.app_version)
print(info.launcher_version)
print(info.python_version)
print(info.python_executable)
print(info.launch_mode)
print(info.log_path)
```

Additional useful fields:

```python
info.project_dir
info.app_dir
info.environment_dir
info.crash_log_dir
info.start_directory
info.instance_id
info.started_at
info.launched
```

Expensive package enumeration should remain optional.

```python
info = pyapp_api.runtime_info(include_packages=True)
```

### Why this matters

Scientific applications could embed runtime information directly into measurement metadata.

```python
metadata = {
    "application": pyapp_api.runtime_info().as_dict(),
    "measurement": measurement_settings,
}
```

That would make it much easier to reproduce a result months later.

### Location

- `app_api.py`
- `scripts/app_api_support.py`
- `scripts/github/issues.py`
- Existing launcher environment construction

### Trade-offs

Every exposed property becomes part of the public compatibility contract. Keep the initial set small and document fallback behavior when running without the launcher.

---

## 4. Extend diagnostics with application-provided context

**Impact: High · Effort: Medium**

### Current situation

The existing API already supports:

```python
pyapp_api.report_error(error)
```

And:

```python
pyapp_api.report_issue(
    extra={"Camera": "Blackfly"},
)
```

That is useful, but applications need a way to register diagnostic context that is automatically available when something fails unexpectedly.

Consider a native crash inside a camera SDK.

The most useful information might be:

```text
Camera backend: FlyCapture2
Camera model: Blackfly
Recording: yes
Resolution: 1920 × 1200
Acquisition FPS: 34.8
Exposure: 320 µs
Last operation: Reading frame
```

The launcher cannot infer that information from a native crash.

### Recommendation

Provide a small persistent diagnostic context API.

```python
pyapp_api.set_diagnostics(
    camera="Blackfly",
    backend="FlyCapture2",
    recording=True,
    resolution="1920x1200",
)
```

Applications could update individual fields:

```python
pyapp_api.set_diagnostics(recording=False)
```

And remove obsolete fields:

```python
pyapp_api.clear_diagnostics("camera", "backend")
```

The watchdog could retain the last successfully published state independently of the application process.

Include it in:

- Crash reports.
- Native interpreter crash reports.
- User-generated problem reports.
- Diagnostic exports.

### Important implementation details

- Do not write to disk for every frame.
- Coalesce frequent updates.
- Restrict values to small, serializable data.
- Apply existing privacy filtering.
- Allow users to inspect information before sharing it.

### Location

- `app_api.py`
- `scripts/runtime/script_wrapper.py`
- `scripts/runtime/bg_watchdog.py`
- `scripts/runtime/process_exit.py`
- `scripts/github/issues.py`
- `scripts/diagnostics.py`

### Trade-offs

Applications may inadvertently register sensitive information. The API needs explicit documentation about what belongs in diagnostics.

This is particularly valuable for native SDKs, GPU libraries and scientific instrumentation.

---

## 5. Improve runtime package installation results and feedback

**Impact: High · Effort: Medium**

### Current situation

The existing package installation API returns a boolean.

```python
success = pyapp_api.add_packages(
    "pypylon",
    permanent=False,
)
```

The actual installation output goes to the launcher log.

Camaconda consequently has to maintain its own background installation thread and tell the user to look at the log if something fails.

### Problem

A boolean cannot distinguish between:

- Missing internet connection.
- Unsupported Python version.
- Incompatible wheel.
- Missing local wheel.
- Dependency conflict.
- Package already installed.
- Installation recorded but deferred.
- Restart required.
- Environment currently locked.

### Recommendation

Retain the existing API for compatibility and introduce a richer result.

```python
result = pyapp_api.install_packages(
    "pypylon",
    scope="local",
)
```

```python
if not result.success:
    print(result.message)
    print(result.log_path)
```

Possible fields:

```python
result.success
result.exit_code
result.message
result.output_tail
result.installed
result.restart_required
result.log_path
```

Optional output callback:

```python
result = pyapp_api.install_packages(
    "pypylon",
    on_output=show_progress,
)
```

The application remains responsible for dispatching updates onto its GUI thread.

### Location

- `app_api.py`
- `scripts/app_api_support.py`
- Existing `_uv()` execution helper
- Existing subprocess logging infrastructure

### Trade-offs

Interpreting arbitrary uv error messages is brittle. Expose the original output and structured information that can be determined reliably.

Avoid building an elaborate error-classification system.

---

# 3. Reliability improvements

## 6. Detect unresponsive applications separately from crashed applications

**Impact: High · Effort: Medium–High**

### Current situation

The template supports:

```python
execution_timeout_seconds = None
restart_after_crash = 0
after_interpreter_crash_script = ""
```

These are useful, but an application can remain alive for hours without making progress.

Examples:

- A hardware SDK blocks inside `read()`.
- A worker thread deadlocks.
- The GUI becomes unresponsive.
- A subprocess stops returning results.
- A recording thread stalls.

A maximum execution duration cannot distinguish a legitimate eight-hour measurement from an application that froze after five minutes.

### Recommendation

Introduce an opt-in heartbeat mechanism.

```python
pyapp_api.heartbeat("acquisition")
```

With configuration such as:

```python
heartbeat_timeout_seconds = 30
```

On timeout:

```text
Camaconda appears unresponsive.

Last application heartbeat: 42 seconds ago
Last operation: Waiting for camera frame

[Wait]    [Create diagnostic report]    [Stop]
```

Optionally allow multiple named heartbeats:

```python
pyapp_api.heartbeat("gui")
pyapp_api.heartbeat("acquisition")
```

Start with reporting and user-controlled recovery. Automatic restart should remain explicitly configurable.

### Location

- `app_api.py`
- `scripts/runtime/bg_watchdog.py`
- `scripts/runtime/script_wrapper.py`
- `developer_settings.py`

### Trade-offs

False positives during intentional blocking operations, debugging or long computations.

A generic background heartbeat generated automatically by the launcher would have limited value because it could continue while the application's critical work is frozen.

---

## 7. Make `keep_awake()` safe for overlapping operations

**Impact: Medium · Effort: Low–Medium**

### Verified implementation limitation

The current implementation effectively does this:

```python
set_awake(True, display)

try:
    yield
finally:
    set_awake(False, False)
```

See [app_api.py:552–566](code/pyapp/DONT_CHANGE/app_api.py#L552).

Consider nested operations on the same thread:

```python
with pyapp_api.keep_awake():
    start_recording()

    with pyapp_api.keep_awake(display=True):
        save_snapshot()

    continue_recording()
```

When the inner context exits, it clears the thread's request even though the outer recording operation is still active.

Camaconda already manages overlapping operations through its own `_active_operations` set.

### Recommendation

Track active requests per thread:

- Number of system-awake requests.
- Number of display-awake requests.

Restore the appropriate combined state whenever a context exits.

Also consider making the helper usable when running directly with `python main.py`. Its underlying Windows implementation is already standalone and standard-library-only.

### Location

- `app_api.py:552–566`
- `scripts/standalone/power.py`

### Trade-offs

Thread ownership matters because Windows associates the request with the calling thread.

Supporting direct invocation changes the current documented fallback behavior, so that part should be an explicit compatibility decision.

**This is one of the best quick wins in the framework.**

---

## 8. Add an installation and environment health check for applications

**Impact: High · Effort: Medium**

### Current situation

The developer tools already have a `status` command that reports settings, uv, Python, environments, shortcuts and internal diagnostics.

That is a good starting point.

### Recommendation

Extend it with an application-level health check that can also be exposed through `pyapp_api`.

```python
health = pyapp_api.check_environment()
```

Example output:

```text
Application environment

✓ Python 3.12.12
✓ Required packages installed
✓ Project lock matches environment
✓ Application folder writable
✓ Log folder writable

⚠ Optional packages installed locally
⚠ One optional package missing

✗ PySpin cannot be imported
  Required vendor DLL unavailable
```

Allow applications to declare additional checks:

```python
pyapp_api.register_health_check(
    "Camera SDK",
    check_camera_sdk,
)
```

For potentially unstable native imports, run the check in an isolated subprocess.

### Location

- Existing developer `status` command
- `scripts/env/venv.py`
- `scripts/diagnostics.py`
- `app_api.py`

### Trade-offs

Some imports have side effects or require physical hardware. Keep detailed checks explicitly triggered and separate from the normal startup path.

---

## 9. Provide an exportable diagnostic bundle

**Impact: High · Effort: Medium**

### Motivation

The framework already has logs, crash reports, issue reporting, version information and internal diagnostics.

When helping a colleague remotely, it would be convenient to collect the relevant information in one operation.

### Recommendation

```text
Developer tools
    → Create diagnostic bundle
```

Or:

```python
path = pyapp_api.export_diagnostics()
```

Example:

```text
Camaconda_diagnostics_2026-12-13.zip
    summary.txt
    runtime.json
    installed_packages.txt
    environment_status.txt
    latest_log.txt
    latest_crash.txt
    application_diagnostics.json
```

Provide a preview of included files and allow the user to exclude individual sections.

Reuse the existing report sanitization logic.

Exclude by default:

- Measurement data.
- Captures.
- User settings containing arbitrary application data.
- Full environment variable dumps.
- Credentials.
- Complete repository contents.

### Location

- `scripts/github/issues.py`
- `scripts/diagnostics.py`
- Existing logging and crash-report modules
- Developer tools menu
- `app_api.py`

### Trade-offs

A ZIP file is easier to share accidentally than individual reports. Privacy filtering and explicit user control are important.

---

# 4. Deployment and dependency management

## 10. Support `pyproject.toml` as an authoritative dependency source

**Impact: High · Effort: Medium–High**

### Current situation

The template already recognizes dependency files and offers to import package declarations.

It also supports:

```python
requirements_path = ""
```

However, Camaconda maintains closely related dependency lists in:

```text
pyproject.toml
code/pyapp/developer_settings.py
.github/workflows/tests.yml
```

The launcher additionally maintains its generated project and lock file.

This creates a recurring synchronization problem.

### Recommendation

Allow the root `pyproject.toml` to be selected as the application's package source.

For example:

```python
package_source = "pyproject.toml"
```

Or extend the existing requirements mechanism:

```python
requirements_path = "../../pyproject.toml"
```

With optional groups:

```python
dependency_groups = ["hardware"]
```

The launcher could still generate its internal environment and `uv.lock` as it does today.

The root project would own the direct application requirements.

### Important distinction

Maintain the current simple configuration:

```python
packages = """
numpy
scipy
"""
```

It remains ideal for small scripts and users unfamiliar with Python packaging.

When an external project file is authoritative, developer tools must respect that ownership rather than introducing a second independently edited list.

### Location

- `scripts/dev_tools/package_files.py`
- `scripts/env/pyproject.py`
- `scripts/env/venv.py`
- `developer_settings.py`
- Package management developer tools

### Trade-offs

Writing back to arbitrary TOML files while preserving formatting and comments is complicated.

I would initially support read-only dependency consumption and make editing behavior explicit.

---

## 11. Add a release readiness check for application developers

**Impact: High · Effort: Medium**

### Motivation

The template already contains migration checks, launcher verification, tests, package tools and self-contained deployment support.

The missing workflow is a single answer to:

> Can I distribute this application to another computer now?

### Proposed command

```text
dev release-check
```

Example:

```text
Release readiness — Camaconda 0.2.0

✓ Application entry point exists
✓ Python version selected
✓ Lock file current
✓ Required packages available
✓ Icons generated
✓ Launcher files intact
✓ Git hooks configured
✓ Application tests passed

⚠ README references an outdated shortcut
⚠ Two dependencies only installed locally
⚠ Optional vendor SDK required for one backend

✗ Required application resource is Git-ignored

Result: Not ready for a fresh installation
```

### Particularly valuable checks

- Missing tracked runtime resources.
- Absolute developer-machine paths.
- Packages present locally but absent from project configuration.
- Mismatched application versions.
- Stale generated lock files.
- Missing icons.
- Launcher settings referring to nonexistent files.
- Application test discovery.
- Compatibility with a clean checkout.

Reuse the existing verification and migration logic instead of implementing another independent checker.

### Location

- `scripts/dev_tools/`
- Existing `status` and `check-migration` implementations
- Existing clean-environment testing infrastructure
- Developer tools menu

### Trade-offs

Static checks cannot prove that arbitrary application resources are complete. Clearly distinguish verified failures from warnings and heuristics.

I would use this feature frequently before sharing an application.

---

## 12. Introduce explicit distribution profiles

**Impact: Medium–High · Effort: Medium**

### Motivation

The framework already provides multiple distribution approaches:

- Standard launcher.
- Self-contained environment.
- Compilation.
- Linux-related tooling.
- Fallback launch scripts.

The user currently has to decide which files and preparation steps apply to each distribution method.

### Recommendation

Provide a guided release export.

```text
Create distribution

1. Standard installation
   Requires internet on first start

2. Offline installation
   Includes Python, uv and packages

3. Developer distribution
   Includes tests and development tools

4. Compiled application
   Uses compilation configuration
```

Produce a separate output directory or archive.

Exclude disposable files such as:

```text
logs/
crash logs/
__pycache__/
.git/
temporary runtime state
developer-specific settings
```

Allow the application to specify additional exclusions:

```python
distribution_exclude = [
    "captures/",
    "local_calibration/",
]
```

### Location

- Existing `make-self-contained` tooling
- `code/pyapp/compilation/`
- Developer tools
- Application distribution configuration

### Trade-offs

An overly aggressive exclusion mechanism can remove necessary resources. Show a manifest and support application-specific overrides.

---

# 5. Improvements to the public API

## 13. Make standalone execution more consistent

**Impact: Medium–High · Effort: Medium**

One of the best features of the template is that applications can run using:

```text
python code/main.py
```

The forwarding module `code/pyapp_api.py` preserves imports when launched directly.

However, many helpers return neutral results without the launcher, including some functionality that is technically independent of the launcher.

I would divide the public API into three categories.

| Functionality | Direct Python execution |
|---|---|
| Runtime information | Fully available where discoverable |
| Windows sleep prevention | Available |
| Native dialogs | Available already |
| Application paths | Available |
| Basic platform diagnostics | Available |
| Package installation | Explicit fallback or unsupported result |
| Launcher watchdog interaction | Requires launcher |
| Launcher restart | Requires launcher |
| Launcher-specific instance management | Requires launcher |

### Recommendation

Expose capability information.

```python
if pyapp_api.supports("package_installation"):
    ...
```

Or:

```python
capabilities = pyapp_api.capabilities()
```

This helps avoid application code that must repeatedly distinguish between launch methods.

### Location

- `app_api.py`
- `scripts/app_api_support.py`
- `code/pyapp_api.py`

### Trade-offs

The framework should avoid becoming responsible for managing arbitrary external Python environments without explicit authorization.

---

## 14. Introduce standard application data directories

**Impact: Medium–High · Effort: Low–Medium**

### Motivation

Applications repeatedly need locations for:

- Logs.
- Configuration.
- Saved application state.
- Cache.
- Temporary files.
- Exports.
- User-generated data.

The template already standardizes several launcher-specific directories.

Camaconda maintains its own locations for captures, calibration, GUI state and related data.

### Recommendation

Provide application-facing path helpers.

```python
paths = pyapp_api.paths()

paths.project
paths.code
paths.logs
paths.crash_logs
paths.config
paths.cache
paths.data
paths.temp
```

Allow optional placement policies:

```python
data_location = "portable"
```

Or:

```python
data_location = "user"
```

| Mode | Typical use |
|---|---|
| Portable | Laboratory application copied between computers |
| User | Application installed into a shared or read-only directory |

Application-specific content and retention policies remain the application's responsibility.

### Location

- `app_api.py`
- Existing launcher path configuration
- `developer_settings.py`

### Trade-offs

Changing default storage locations could break existing applications. Introduce this as an opt-in API without migrating existing data automatically.

---

# 6. What belongs in PyApp Template versus Camaconda?

This distinction is important. I would deliberately keep the framework independent of scientific camera concepts.

| Improvement | PyApp Template | Camaconda |
|---|:---:|:---:|
| Graceful shutdown protocol | ✓ | Integrate |
| Recording queue management | | ✓ |
| Persistent optional packages | ✓ | Select packages |
| Camera SDK discovery | | ✓ |
| Generic diagnostics API | ✓ | Provide camera details |
| Camera health checks | Provide infrastructure | Implement checks |
| Runtime version information | ✓ | Save in metadata |
| Measurement timestamps | | ✓ |
| Offline TIFF playback | | ✓ |
| Sleep prevention | ✓ | Request during operations |
| Heartbeat monitoring | ✓ | Publish progress |
| Gaussian fit validation | | ✓ |
| Distribution readiness | ✓ | Declare resources |
| Application configuration presets | | ✓ |
| Crash diagnostic export | ✓ | Add measurement context |
| Windows device pairing | | ✓ |
| Application data paths | ✓ | Define contents |
| Automatic event capture | | ✓ |

The framework should supply reusable infrastructure. Each application should retain ownership of its domain-specific behavior.

---

# 7. Existing PyApp capabilities Camaconda could already use

There are also several improvements that require little or no framework development.

## Use the existing issue-report API

Camaconda currently has its own:

```text
code/src/gui/feedback.py
```

The template already supports:

```python
pyapp_api.report_issue(
    kind="bug",
    extra={
        "Camera": camera.description,
        "Backend": camera.type_name,
    },
)
```

This could consolidate version reporting, log collection and issue preparation.

Retain a direct-execution fallback.

## Use taskbar progress

The existing:

```python
pyapp_api.set_progress(fraction)
```

Could display progress during:

- M² point capture.
- Background averaging.
- Stability runs.
- Timed recordings.
- Large snapshot averages.

## Use native notifications

```python
pyapp_api.notify(
    "Recording finished",
    "1,842 frames saved",
    open_path=recording_path,
)
```

Particularly useful for unattended measurements.

## Use handled-error reporting

```python
except Exception as error:
    pyapp_api.report_error(
        error,
        note="Camera backend failed during acquisition",
    )
```

Appropriate for significant unexpected failures. Repeated acquisition errors should be rate-limited to avoid filling the crash-log directory.

## Reconsider instance policy

Camaconda currently uses:

```python
instance_policy = "allow"
```

Depending on whether simultaneous camera sessions are desired, the existing `"focus"` or `"ask"` policies may be preferable.

I would retain multiple instances if separate cameras are an intended workflow.

---

# 8. What I would avoid adding to PyApp Template

| Proposal | Reason |
|---|---|
| Built-in Qt integration as a mandatory dependency | Would compromise framework independence |
| Hardware-specific classes | Belong in application code |
| A generic acquisition-thread framework | Application timing and ownership requirements vary too much |
| A complete application configuration framework | Existing Python settings and application-specific persistence are sufficient |
| Mandatory background services | Increases deployment complexity |
| A second package manager | uv already handles the central requirements |
| Automatic online telemetry | Unnecessary for the intended applications |
| Automatic restart of every unresponsive process | Risk of repeating hardware operations or losing unfinished work |
| A large plugin architecture | Insufficient concrete need |
| More startup checks on every launch | Preserve the fast startup path |
| Automatic modification of arbitrary external Python environments | Creates avoidable dependency-management surprises |

I would also preserve the launcher's existing Python 3.8 and standard-library-only implementation constraint. The applications themselves can continue using newer Python versions and specialized dependencies.

---

# 9. Ranked recommendations

| Rank | Framework improvement | Impact | Effort | Priority |
|---:|---|---|---|---|
| **1** | **Graceful shutdown with bounded cleanup extensions** | High | Medium | Essential |
| **2** | **Persistent installation-specific optional packages** | High | Medium–High | Essential |
| **3** | **Structured runtime information API** | High | Low–Medium | Quick win |
| **4** | **Application-provided crash diagnostics** | High | Medium | High |
| **5** | **Structured package installation results** | High | Medium | High |
| 6 | Nested and overlapping sleep prevention | Medium | Low | Quick win |
| 7 | Release readiness command | High | Medium | High |
| 8 | Exportable diagnostic bundle | High | Medium | High |
| 9 | Authoritative `pyproject.toml` dependencies | High | Medium–High | High |
| 10 | Application environment health checks | High | Medium | High |
| 11 | Unresponsive application detection | High | Medium–High | Long-term |
| 12 | Standard application data directories | Medium–High | Low–Medium | Quick win |
| 13 | Consistent standalone API capabilities | Medium–High | Medium | Medium |
| 14 | Guided distribution profiles | Medium–High | Medium | Medium |

---

# 10. What I would personally implement next

If I were maintaining PyApp Template, I would choose these five development packages.

### 1. Runtime information and paths

```python
pyapp_api.runtime_info()
pyapp_api.paths()
```

Small implementation, immediate benefit for almost every application.

### 2. Improved optional dependency management

```python
pyapp_api.install_packages(
    "pypylon",
    scope="local",
)
```

Include structured results and useful installation feedback in the same development effort.

### 3. Graceful application shutdown

```python
pyapp_api.on_shutdown_requested(callback)
```

Make the framework suitable for applications that must finish writing data or release hardware.

### 4. Application diagnostics and support bundles

```python
pyapp_api.set_diagnostics(...)
pyapp_api.export_diagnostics()
```

Particularly valuable when distributing applications to colleagues who are unfamiliar with Python.

### 5. Release readiness verification

```text
dev release-check
```

Provide a reliable, repeatable way to verify that an application is ready to leave the developer's computer.

---

**My overall assessment:** PyApp Template is already mature in terms of getting Python applications installed and running. I would now concentrate on what happens **while applications are running, when they encounter problems, and when they are distributed to other computers**.

That is where the Camaconda use case exposes the greatest opportunities for the framework as a whole.

*Verification scope: Current source code, configuration, public API, documentation and Camaconda integration were inspected. No runtime tests, physical hardware tests, installation attempts or file modifications were performed.*
