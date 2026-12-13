# Camaconda — Comprehensive repository review

**Reviewed revision:** `3ef68bb`  
**Scope:** Application architecture, camera backends, acquisition, image processing, scientific analysis, GUI, data persistence, launcher integration, dependencies, tests and documentation.

**No files were modified.** This was a read-only review. I did not launch the application, run the test suite or operate physical cameras. Findings are based on source inspection and calculations. Hardware-dependent conclusions are explicitly marked.

## Executive summary

Camaconda is considerably more capable than its short README introduction suggests. It already combines a scientific camera viewer, beam profiler, beam stability analyzer, M² measurement application and data acquisition system.

Its biggest opportunities are in **measurement integrity, reliable acquisition and reproducibility**. These would deliver more practical value than adding another collection of plots or camera backends.

The most important findings are:

- Automatic exposure changes can affect ongoing measurements without sufficient tracking of which exposure produced which frame.
- M² measurements can overlook saturation when camera averaging is enabled.
- CSV logging can repeatedly save an old measurement with new timestamps.
- Large frame averages can consume tens of gigabytes of RAM.
- The reported OpenCV ellipse failure has a plausible cause in unrestricted fit dimensions.
- Camera-specific calibration and camera-type-specific preferences can conflict.
- Existing acquisition and saving infrastructure provides an excellent foundation for offline analysis and automatic event capture.

I would concentrate the next development cycle on making Camaconda a **measurement application whose saved results can be trusted and reproduced**, followed by features that simplify actual laboratory work.

---

# 1. Understanding the repository

## 1.1 Architecture

The application has a sensible separation of responsibilities.

```text
Setup / PyApp launcher
        │
        ▼
    code/main.py
        │
        ▼
    MainWindow ──────────────────────────── GUI controls and plots
        │                                         ▲
        ▼                                         │
    AcquisitionLoop ──────────────────────── SharedData
        │                                         ▲
        ├── CameraHandler                         │
        │     └── Camera backend                  │
        │                                         │
        ├── Image corrections and processing      │
        ├── FitLoop ─────── Gaussian fitting ─────┤
        ├── MetricsLoop ─── D4σ, D80, history ────┘
        │
        ├── Snapshot / background capture
        ├── VideoRecorder
        ├── Diff reference capture
        └── M² frame capture
```

| Component | Responsibility |
|---|---|
| `code/main.py` | Qt application entry point and multiprocessing initialization |
| `code/cameras/` | Camera discovery, hardware abstraction, SDK integration and device-specific settings |
| `code/src/core/acquisition.py` | Acquisition, processing coordination, fitting, metrics and measurement collection |
| `code/src/core/state.py` | Shared settings and thread-safe data exchange |
| `code/src/core/saving.py` | Snapshots, calibration persistence and video recording |
| `code/src/analysis/` | Gaussian fitting, second moments, image processing, stability, dead pixels and M² |
| `code/src/gui/main_window.py` | Application coordination and user interaction |
| `code/src/gui/sidebar/` | Individual control groups |
| `code/src/gui/panels.py` | Stability, M² and 3D visualization |
| `code/pyapp/` | Installation, environment management, launching and distribution |
| `code/src/tests/` | Application-level regression coverage |

The architecture is appropriate for a desktop scientific measurement application. I would retain it.

## 1.2 Intended users and workflows

The implementation suggests four principal workflows.

| Workflow | Typical use |
|---|---|
| Beam alignment | Connect a camera, adjust exposure, inspect the beam, use crosshairs, profiles and Gaussian fitting |
| Quantitative characterization | Subtract background, select an ROI, measure beam diameters, ellipticity and position |
| Long-term monitoring | Record power, centroid and beam size, evaluate stability and observe disturbances |
| Beam propagation measurement | Move a camera along the propagation axis, capture beam widths and determine M² |

There is also a secondary developer workflow around integrating new cameras and distributing the application to Windows users without requiring Python knowledge.

## 1.3 Existing capabilities worth preserving

I specifically checked for existing implementations before developing the recommendations.

| Area | Already implemented |
|---|---|
| Camera support | Boson, PointGrey, WinCam, HIKMICRO, Seek Thermal, Basler, Allied Vision, IDS, Thorlabs, GenICam, pylablib, generic cameras and simulation |
| Camera management | Discovery, recent cameras, automatic reconnect, SDK installation assistance and camera-specific settings |
| Exposure | Hardware controls, configurable limits, automatic exposure reduction and software display gain |
| Corrections | Background subtraction, background compatibility checks, dead pixel correction and two-photon correction |
| Beam characterization | Rotated and symmetric Gaussian fitting, D4σ, D80, centroid, ellipticity and fit error |
| Fit controls | Parameter bounds, fit-rate limitation, ROI restrictions and fit-limit warnings |
| Visualization | Profiles, contours, crosshairs, saturation highlighting, ROI view, 3D height map and difference images |
| Monitoring | Metric history, CSV logging, stability measurements and power warnings |
| M² | Multiple positions, saved sessions, uncertainty estimates, outlier detection, beam axes and sampling coverage advice |
| Saving | TIFF, PNG, MP4, raw TIFF recordings, embedded metadata, annotated screenshots and collision handling |
| Performance | Separate acquisition and analysis loops, optional process-based fitting, demand-driven calculations and minimized-window behavior |
| Development | Camera template, simulated camera, automated tests, Ruff, strict Pyrefly configuration and GitHub workflows |

Several of these capabilities are already unusually comprehensive for a custom laboratory application.

## 1.4 Dependencies and development infrastructure

The dependency choices are broadly reasonable.

- PySide6 and pyqtgraph suit the interactive desktop interface.
- NumPy, SciPy, Numba and OpenCV cover the computational requirements.
- tifffile is appropriate for scientific image persistence.
- Hardware SDKs are generally isolated behind optional camera backends.
- PyApp handles a substantial amount of Windows deployment complexity.

The project specifies Python 3.10 or newer, while the launcher and application CI target Python 3.12. Ruff and Pyrefly versions are explicitly specified.

I found no compelling reason to introduce another major dependency or GUI framework.

---

# 2. Existing problems that should be fixed

These recommendations have the highest priority because they affect existing functionality.

## 1. Prevent incorrect measurements during exposure and gain changes

**Impact: High · Effort: Medium · Confidence: High**

### Problem

The acquisition loop reads a frame before applying changed camera controls.

In [acquisition.py:445–451](code/src/core/acquisition.py#L445), the order is effectively:

```python
raw = self.camera.read()
self._apply_camera_controls(camera)
```

Later processing can associate that already acquired frame with the newly applied exposure.

There are three related problems:

- Camera averaging can retain frames acquired under previous exposure or gain conditions.
- Snapshot metadata uses the requested settings, including when a hardware write failed.
- Automatic exposure reduction can change the measurement conditions during a capture.

The application already distinguishes successfully applied controls in `_control_conditions()`. That is a useful foundation.

### Why it matters

Consider a camera averaging ten frames when exposure changes from 1,000 µs to 500 µs.

The next output may contain nine frames from the previous exposure and one from the new exposure. A saved measurement can nevertheless indicate 500 µs.

That produces a misleading result even if the image looks perfectly reasonable.

### Implementation

- Associate each acquired frame with its applicable control settings.
- Increment a measurement-state identifier whenever exposure or gain changes successfully.
- Reset affected rolling averages when the measurement state changes.
- Invalidate or restart multi-frame captures if their measurement conditions change.
- Save requested and successfully applied values separately when they differ.
- Allow camera backends to specify a settling period where necessary.

Use the existing compatibility checks in `_collect_diff_reference()` as the implementation pattern.

### Location

- `code/src/core/acquisition.py:445–487`
- `code/src/core/acquisition.py:890–928`
- `code/src/core/acquisition.py:930–1017`
- `code/src/gui/main_window.py:1172–1210`
- `code/src/core/state.py`

### Trade-offs

Resetting averages introduces a short settling period. The number of frames delayed by actual hardware depends on the camera backend and needs physical verification.

**This would be my highest-priority change.**

---

## 2. Detect M² saturation before camera averaging

**Impact: High · Effort: Low–Medium · Confidence: High**

### Problem

Camaconda already rejects saturated M² measurements. However, the saturation check receives camera-averaged image data.

The relevant path is:

1. Camera averaging in `acquisition.py:475`.
2. The averaged image is passed into `_collect_capture_frame()` at line 516.
3. `np.maximum.reduce(request.raw)` determines the peak at line 854.
4. The M² panel rejects peaks at or above 99% in `panels.py:1120`.

The maximum is consequently calculated **after the first averaging stage**.

### Example

Suppose four consecutive frames contain the following peak values at the same pixel:

| Frame | Peak |
|---|---:|
| 1 | 100% |
| 2 | 70% |
| 3 | 70% |
| 4 | 70% |
| **Average** | **77.5%** |

The averaged image can pass the M² saturation check even though the sensor clipped during acquisition.

The exact outcome depends on the rolling-average history.

### Implementation

Maintain a separate maximum image or saturation mask from individual camera frames before averaging.

For M²:

- Evaluate saturation inside the selected ROI.
- Preserve the existing averaged image for diameter calculations.
- Reject or explicitly flag any measurement containing clipped original frames.
- Record the maximum observed raw percentage in the session metadata.

The acquisition loop already computes raw maxima and clipped pixel counts.

### Location

- [acquisition.py:454–475](code/src/core/acquisition.py#L454)
- `code/src/core/acquisition.py:821–854`
- [panels.py:1120–1127](code/src/gui/panels.py#L1120)
- `code/src/tests/test_acquisition.py`
- `code/src/tests/test_gui.py`

### Trade-offs

An additional maximum image requires some memory. Persistent defective pixels must be handled consistently with the dead pixel correction policy.

---

## 3. Prevent stale values from appearing as new CSV measurements

**Impact: High · Effort: Low–Medium · Confidence: High**

### Problem

The metrics loop publishes its latest measurement through `shared.latest_metrics`.

The data logger periodically retrieves that value.

In [sidebar/data_log.py:127–139](code/src/gui/sidebar/data_log.py#L127):

```python
values = dict(window.shared.latest_metrics.get() or {})
```

The logger then assigns the current writing time to the row.

There is no check that a new measurement has arrived since the previous logged row.

### Why it matters

If the camera temporarily stops delivering frames, a CSV file can contain:

| Time | Beam diameter |
|---|---:|
| 12:00:00 | 302.4 µm |
| 12:00:01 | 302.4 µm |
| 12:00:02 | 302.4 µm |
| 12:00:03 | 302.4 µm |

Those entries could represent four measurements or one measurement repeated four times.

The acquisition code eventually handles disconnects, but temporary stalls and slow cameras remain relevant.

### Implementation

Publish the metrics with:

- Frame sequence number.
- Acquisition timestamp.
- Measurement timestamp, where different.
- Optional fit age.

When a logging interval elapses without a fresh measurement, write an empty measurement row with a missing-data indicator or skip the row according to an explicit policy.

Use the acquisition timestamp for the scientific data and retain elapsed logging time separately.

### Location

- `code/src/core/state.py:254`
- `code/src/core/acquisition.py:1630–1682`
- `code/src/gui/sidebar/data_log.py:127–139`
- `code/src/core/data_log.py:81–106`

### Trade-offs

Existing analysis scripts may expect regularly spaced numeric rows. Keeping the current interval and writing empty values would minimize compatibility issues.

---

## 4. Fix and contain invalid Gaussian ellipse rendering

**Impact: High · Effort: Low · Confidence: High for missing validation, medium for the reported cause**

### Problem

The repository's `TODO.md` contains repeated OpenCV failures originating from `cv2.ellipse()`.

I inspected the actual implementation in [processing.py:870–909](code/src/analysis/processing.py#L870).

The axes are already converted through:

```python
ax = max(1, round(float(axis_x)))
ay = max(1, round(float(axis_y)))
```

Consequently, simply converting NumPy integers to Python integers is unlikely to resolve the underlying issue.

A more plausible explanation is an excessively large fit diameter.

In [fitting.py:118–121](code/src/analysis/fitting.py#L118), an unspecified maximum diameter can become infinity.

The fitting result is subsequently converted back to full-resolution coordinates and passed into OpenCV.

A very large but finite Python integer can exceed the range accepted by OpenCV's native drawing interface.

**I have not reproduced the particular failure from the TODO traceback.**

### Implementation

- Validate all ellipse coordinates and axes before drawing.
- Reject nonfinite or unrepresentable geometry.
- Skip negligible or impractical overlays.
- Preserve the fit result for diagnostic inspection.
- Log the rejected geometry once per failure episode.
- Ensure an overlay failure cannot interrupt acquisition.

Add a focused regression case for extreme diameters and centers.

### Location

- `code/src/analysis/processing.py:813–933`
- `code/src/analysis/fitting.py:118–121`
- `code/src/core/acquisition.py:1212–1261`
- `code/src/tests/test_processing_and_fit.py`

### Trade-offs

An extreme fit may temporarily have no visible ellipse. That is preferable to repeated acquisition-loop exceptions.

I would avoid silently clamping the ellipse to an arbitrary size because that would display misleading geometry.

---

## 5. Replace memory-intensive multi-frame capture with incremental accumulation

**Impact: High · Effort: Medium · Confidence: High**

### Problem

Snapshots and M² captures retain complete frame arrays in lists.

The averaging helper subsequently performs:

```python
np.mean(np.stack(frames).astype(np.float64), axis=0)
```

This creates large temporary arrays in addition to the retained frames.

The GUI permits:

- 999 frames per snapshot.
- 1,000 frames per M² measurement.

### Memory estimate

Using the documented Blackfly resolution of 1920 × 1200:

| Allocation | Approximate memory |
|---|---:|
| One uint16 frame | 4.39 MiB |
| 100 uint16 frames | 439 MiB |
| 999 uint16 frames | 4.29 GiB |
| 999 stacked uint16 frames | 4.29 GiB |
| 999 converted float64 frames | 17.15 GiB |
| **Combined during conversion** | **25.72 GiB** |

This excludes background-subtracted frames, rolling averages, GUI buffers, recording queues and other application memory.

These are calculated array sizes, not measured process memory.

### Implementation

Use incremental accumulation:

```python
total += frame
count += 1
```

At completion, divide once and convert to the existing output type.

For M², maintain an additional running maximum image.

Camaconda already demonstrates the appropriate approach in `_collect_diff_reference()`.

Preserve the current single-frame behavior and verify numerical equivalence for multi-frame captures.

### Location

- [processing.py:707–711](code/src/analysis/processing.py#L707)
- `code/src/core/acquisition.py:757–879`
- `code/src/core/acquisition.py:890–928`
- `code/src/gui/sidebar/saving.py:69–71`
- `code/src/gui/panels.py:868–874`

### Trade-offs

Incremental summation can introduce small floating-point rounding differences. The accumulation dtype and existing output precision should be preserved deliberately.

This improvement simultaneously addresses performance, stability and the M² saturation problem.

---

## 6. Prevent recordings from silently spanning incompatible camera states

**Impact: High · Effort: Medium · Confidence: High**

### Problem

Recording settings and camera information are captured at recording start.

The recording implementation accepts subsequent frames without checking whether:

- The camera changed.
- The camera disconnected and reconnected.
- Resolution changed.
- Rotation changed the output dimensions.
- The pixel dtype or power scale changed.

`AcquisitionLoop.reset_display()` cancels several pending operations, including snapshots and M² captures, but does not stop the recorder.

Additionally, maximum recording duration is checked in `VideoRecorder.add()`. If frames stop arriving, the duration check also stops running.

### Why it matters

A recording may contain data from different acquisition conditions while its metadata describes only the original camera.

MP4 encoding is particularly sensitive to frame dimensions changing during recording.

### Implementation

Store a recording signature containing:

```text
Camera identity
Frame dimensions
Pixel dtype
Orientation
Power scale
Recording format
```

If an incompatible change occurs:

- Finalize the current recording.
- Display the reason.
- Optionally start a numbered continuation after reconnecting.

Check recording deadlines independently of incoming frames.

### Location

- `code/src/core/saving.py:326–494`
- `code/src/core/acquisition.py:572`
- `code/src/core/acquisition.py:614–667`
- `code/src/gui/main_window.py:2334–2405`

### Trade-offs

Users may prefer a single continuous file across temporary disconnects. Numbered segments provide a reasonable compromise while preserving traceability.

---

## 7. Correct M² sampling coverage when positions are repeated

**Impact: Medium–High · Effort: Low · Confidence: High**

### Problem

Camaconda intentionally permits repeated measurements at the same propagation position.

The GUI even asks whether a repeated position is intentional.

However, `CausticFit.coverage()` counts every measurement row:

```python
return int((distance <= z_r).sum()), int((distance >= 2 * z_r).sum())
```

The minimum point-count message also uses the number of measurements.

The actual caustic fit already checks for distinct positions when deciding whether a fit is possible.

### Example

| Position | Repetitions |
|---|---:|
| −50 mm | 4 |
| 0 mm | 5 |
| +50 mm | 4 |

There are thirteen measurements but only three distinct positions.

Depending on the fitted Rayleigh length, the coverage display can indicate sufficient near-waist and far-field sampling.

### Implementation

Count distinct valid propagation positions for coverage and minimum-position advice.

Present both:

```text
13 measurements at 3 positions
Near waist: 1/5 positions
Far field: 2/5 positions
```

Retain repeated measurements in the fit initially to preserve current numerical behavior.

### Location

- [m2.py:82–104](code/src/analysis/m2.py#L82)
- `code/src/analysis/m2.py:125–132`
- `code/src/analysis/m2.py:345–389`
- `code/src/gui/panels.py:1002–1009`
- `code/src/tests/test_processing_and_fit.py:512–578`

### Trade-offs

A tolerance is necessary if practically identical positions can be entered through slightly different floating-point values.

---

## 8. Separate camera-unit preferences from camera-type defaults

**Impact: High · Effort: Low–Medium · Confidence: High**

### Problem

Camaconda already stores backgrounds, dead pixels and limits per camera unit.

Pixel size, exposure and gain are stored per camera type in [camera_preferences.py](code/src/gui/camera_preferences.py):

```python
return f"camera/{camera.type_name}/{name}"
```

This can produce incorrect physical measurements when switching between different models supported by the same backend.

### Example

A user connects two machine-vision cameras:

| Camera | Pixel size |
|---|---:|
| Camera A | 3.45 µm |
| Camera B | 5.86 µm |

If Camera A's manually entered pixel size is restored for Camera B, a measured diameter of 100 pixels is reported as 345 µm instead of 586 µm.

That is a **41.1% underestimate**.

### Implementation

Reuse the existing `camera.calibration_key`.

Preference order:

1. Explicit preference for the individual camera.
2. Hardware-reported pixel size.
3. Camera model or backend default.
4. Unset.

Use the existing per-type value as a migration fallback where appropriate, with an explicit indication when calibration is inherited.

### Location

- `code/src/gui/camera_preferences.py`
- `code/src/gui/main_window.py:1945–2025`
- `code/cameras/base.py:121–124`
- `code/src/core/saving.py:136–140`

### Trade-offs

Some generic cameras lack reliable serial numbers. Camaconda should indicate when it falls back to a device path or less stable identity.

---

## 9. Make multi-camera identification and reconnects reliable

**Impact: High for relevant users · Effort: Medium–High · Confidence: High for implementation limitation**

### Problem

Two hardware backends rely on enumeration order.

**Boson**

- Selecting a video device can use the first available FLIR COM port.
- Selecting a COM port pairs the nth port with the nth matching video device.
- Video indexes are cached by COM port.

**PointGrey**

- The nth matching DirectShow camera is assumed to correspond to the nth SDK camera.

These assumptions can fail after unplugging devices, changing USB ports or connecting multiple cameras of the same family.

### Why it matters

The displayed image may belong to a different camera from the serial control connection. Calibration data and correction commands could consequently be associated with the wrong device.

I have verified the mapping logic, but have not reproduced an incorrect physical connection.

### Implementation

- Prefer serial numbers and Windows device/container identities.
- Invalidate cached indexes after device-list changes and unsuccessful opens.
- Verify the connected identity against the requested source.
- When pairing is ambiguous, offer an explicit pairing dialog.
- Remember confirmed pairings.

Reuse the existing device-path discovery and calibration identity infrastructure.

### Location

- `code/cameras/flir_boson/camera.py:79–85`
- `code/cameras/flir_boson/camera.py:153–184`
- `code/cameras/flir_pointgrey/camera.py:95–106`
- `code/cameras/flir_pointgrey/flycapture.py`
- `code/cameras/discovery.py`
- `code/cameras/base.py:295–315`

### Trade-offs

Windows device identity handling is more complicated than index-based selection. Some devices expose insufficient information for automatic pairing.

For a setup with only one camera, the current behavior will often be adequate.

---

## 10. Detect unsuccessful image writes

**Impact: Medium–High · Effort: Low · Confidence: High**

### Problem

PNG snapshots currently call:

```python
cv2.imwrite(str(path), cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR))
```

The return value is ignored. The JSON sidecar is then written and the snapshot path returned.

A failed image write can therefore produce metadata and an apparent success message without a valid image.

The M² plot export similarly ignores the return value of Qt's `save()`.

The annotated screenshot implementation already checks its return value correctly.

### Implementation

- Check the result of `cv2.imwrite()`.
- Raise an `OSError` on failure.
- Write metadata only after the image succeeds.
- Check `QPixmap.save()` for M² plot exports.
- Report partial failures explicitly.

### Location

- [saving.py:121–125](code/src/core/saving.py#L121)
- `code/src/gui/panels.py:1235–1238`
- Existing pattern in `code/src/gui/main_window.py:1832`

### Trade-offs

Minimal. This is a straightforward correctness improvement.

---

# 3. High-value new features

These would substantially expand the usefulness of Camaconda without fundamentally changing its architecture.

## 11. Offline analysis and raw recording playback

**Impact: High · Effort: Medium–High**

### Motivation

Camaconda can already save scientific TIFF snapshots and recordings, reload difference references and reopen M² sessions.

There is no equivalent general-purpose source for reopening a saved measurement and exploring it through the normal live-analysis interface.

This is probably the most valuable entirely new feature.

A user should be able to:

- Open yesterday's beam image.
- Change the ROI.
- Compare Gaussian and D4σ diameters.
- Inspect background subtraction.
- Analyze frames from a recording.
- Investigate an unexpected beam disturbance.
- Reproduce a reported bug without access to the original camera.

### Suggested interface

```text
Camera source
├── FLIR Boson
├── Blackfly
├── Simulated Beam
├──────────────────────
├── Open snapshot…
└── Open recording…
```

For recordings:

```text
◀  ❚❚  ▶      Frame 142 / 1800      1×
──────────────●────────────────────────
```

### Implementation

Introduce a file-backed camera source using the existing camera abstraction.

- Read Camaconda TIFF metadata with tifffile.
- Load only the requested recording page.
- Implement play, pause, frame stepping and seeking.
- Restore saved pixel size and power scale.
- Explicitly indicate which corrections have already been applied.
- Prevent saved orientation, dead pixel correction or background subtraction from being inadvertently applied twice.
- Disable hardware-only controls.

Reuse the TIFF-reading logic from `diff_reference.py`.

### Location

- New `code/cameras/file_source/`
- `code/cameras/base.py`
- `code/src/core/diff_reference.py`
- `code/src/core/saving.py`
- `code/src/gui/sidebar/camera.py`
- `code/src/gui/main_window.py`

### Trade-offs

Playback creates questions about timestamps, repeated frames and already processed images. Initially limiting support to Camaconda's own TIFF formats would keep the implementation manageable.

**I would implement this before adding further camera backends.**

---

## 12. Measurement quality indicator

**Impact: High · Effort: Medium**

### Motivation

Camaconda already calculates or detects many conditions that affect measurement reliability:

- Saturation.
- Fit error.
- Fits near parameter limits.
- Missing pixel size.
- Incompatible backgrounds.
- Beam truncation during M² analysis.
- Camera disconnection.

These are distributed across different controls, overlays, warnings and terminal messages.

A user looking at a diameter of `324.8 µm` cannot immediately tell whether there are reasons to distrust it.

### Suggested interface

```text
Beam diameter      324.8 µm
Measurement        ⚠ Check conditions

• Beam approaches ROI boundary
• Background unavailable
• Fit diameter at upper limit
```

Or:

```text
Measurement        ✓ No detected issues
```

Avoid claiming that a measurement is scientifically valid merely because no automatic check failed.

### Implementation

Combine existing diagnostic information into a small set of explicit conditions.

For example:

| Condition | Suggested response |
|---|---|
| Saturation | Reduce exposure |
| ROI truncation | Enlarge ROI |
| Fit near a boundary | Review fit constraints |
| Missing pixel calibration | Enter pixel size |
| Exposure recently changed | Wait for averaging to settle |
| Stale fit | Wait for new fit |
| Background mismatch | Capture a new background |

Provide applicability per measurement method. A bad Gaussian fit should not automatically invalidate D4σ or D80.

Store the flags with snapshots and optionally with CSV rows.

### Location

- `code/src/core/state.py`
- `code/src/core/acquisition.py`
- `code/src/analysis/m2.py`
- `code/src/gui/main_window.py`
- `code/src/gui/sidebar/metrics.py`
- `code/src/core/saving.py`

### Trade-offs

Poorly chosen thresholds could create excessive warnings. Start with directly observable conditions and avoid an arbitrary combined quality percentage.

---

## 13. Beam alignment mode with a stored target

**Impact: High · Effort: Medium**

### Motivation

Crosshairs, peak detection, Gaussian centers, centroids, difference images and position histories already exist.

A common alignment task is more specific:

> Restore the beam to the position and size it had yesterday.

The current tools provide the underlying information, but a dedicated target-based workflow would make this substantially easier.

### Suggested interface

```text
Alignment

[Set current beam as target]

Position error
ΔX       +12.4 µm
ΔY        −8.1 µm
Radial    14.8 µm

Diameter change    +2.3%

Tolerance          20 µm
Status             ● Within tolerance
```

The image could display:

- A fixed target crosshair.
- A live measured center.
- A displacement arrow.
- An optional tolerance circle.

### Implementation

Store a lightweight reference containing:

- Camera identity.
- Pixel size.
- Image orientation.
- Reference center.
- Center method.
- Optional beam diameters.

Allow the user to select Gaussian center, centroid or peak.

Reuse current metric values and image-coordinate transformations. Make the computation demand-driven so enabling alignment only activates the necessary calculations.

### Location

- `code/src/core/state.py`
- `code/src/core/acquisition.py`
- `code/src/gui/image_view.py`
- `code/src/gui/roi_view.py`
- `code/src/gui/sidebar/metrics.py`
- `code/src/gui/recent_settings.py`

### Trade-offs

A saved target becomes invalid when the camera or imaging geometry changes. Store identity and orientation information and require confirmation where compatibility is uncertain.

This would be particularly useful for optical setups that are regularly dismantled or adjusted.

---

## 14. Automatic event capture with pre-trigger history

**Impact: High · Effort: Medium–High**

### Motivation

Camaconda already detects warning episodes and optionally records video.

The missing connection is automatic preservation of the frames surrounding an unexpected event.

Examples include:

- A sudden increase in brightness.
- Beam disappearance.
- A temporary displacement.
- A large beam-width change.
- A short disturbance that disappears before the user can press Save.

### Suggested workflow

```text
Automatic capture                 ☑

Trigger       Peak exceeds 95%
Before        2 seconds
After         3 seconds
Cooldown      30 seconds

Maximum memory       512 MB
```

On trigger, save:

```text
event_2026-12-13_14-32-18/
    frames.tif
    metrics.csv
    event.json
```

### Implementation

- Add an optional bounded deque of timestamped frames.
- Reuse the existing power-warning episode detection.
- Trigger once per episode.
- Pass event data to the existing asynchronous saving infrastructure.
- Limit memory by bytes.
- Support reduced capture rates for large cameras.

Begin with saturation and power-threshold triggers. Expand to centroid displacement or width changes after the basic mechanism proves useful.

### Location

- [acquisition.py:1263–1307](code/src/core/acquisition.py#L1263)
- `code/src/core/saving.py`
- `code/src/gui/sidebar/saving.py`
- `code/src/core/state.py`

### Trade-offs

A five-second full-resolution buffer at 35 FPS can require substantial memory. The feature should be opt-in and display its expected memory consumption.

Saving events must never block the acquisition thread.

---

## 15. Named measurement configurations

**Impact: Medium–High · Effort: Medium**

### Motivation

Camaconda has extensive GUI persistence, but restoring the previous state addresses only one workflow.

Users may repeatedly alternate between:

- Fast beam alignment.
- Precise beam characterization.
- Long-term stability measurements.
- Thermal-camera monitoring.
- Two-photon imaging.
- M² measurements.

Reconfiguring the application is both inconvenient and a source of measurement inconsistencies.

### Implementation

Add named configurations that capture a deliberate subset of settings.

```text
Configuration

[Beam alignment        ▼]

Save as…
Update configuration
Export…
Import…
```

Possible presets:

| Configuration | Characteristics |
|---|---|
| Alignment | Fast display, simple center tracking, low averaging |
| Characterization | Background correction, Gaussian fit, D4σ and D80 |
| Stability | Reduced display workload, metric logging and longer history |
| M² | Suitable averaging and measurement controls |

Reuse the existing GUI state serialization.

Keep physical camera calibration, file paths and active operations separate from portable configurations unless explicitly included.

### Location

- `code/src/gui/recent_settings.py`
- `code/src/gui/qt_helpers.py`
- `code/src/gui/camera_preferences.py`
- `code/src/gui/main_window.py`
- `code/src/core/state.py`

### Trade-offs

Configuration compatibility becomes a maintenance responsibility. A versioned, explicit list of supported settings would be sufficient.

---

## 16. Make recordings scientifically traceable

**Impact: High · Effort: Medium**

### Motivation

Raw TIFF videos currently store an initial frame rate and settings on the first page.

The frame rate is derived from the current acquisition rate, with a fallback of 30 FPS.

This is useful for playback, but insufficient for reconstructing the timing of a scientific recording.

Examples:

- Acquisition slows during a processing-intensive operation.
- The recording queue drops frames.
- Exposure changes automatically.
- The camera briefly stalls.
- The computer switches to battery power.

### Implementation

Store per-frame timing and acquisition information alongside the recording.

```text
frame_index
source_frame_index
elapsed_s
acquisition_time
exposure
gain
clipped_pixels
dropped_since_previous
```

A companion CSV would be particularly convenient for Python analysis.

For TIFF, per-page metadata is another option. Preserve the existing first-page metadata for compatibility.

Also distinguish:

- Camera frame rate.
- Recorded frame rate.
- Nominal playback frame rate.

### Location

- `code/src/core/saving.py:301–320`
- `code/src/core/saving.py:358–495`
- `code/src/core/acquisition.py`
- `code/src/gui/main_window.py:2363–2373`

### Trade-offs

Sidecar files can become separated from recordings. Per-page metadata slightly increases complexity and file size.

I would use a sidecar initially because it is easy to inspect and analyze.

---

# 4. Performance and resource efficiency

## 17. Limit recording memory by bytes and expose recording health

**Impact: High · Effort: Low–Medium · Confidence: High**

### Problem

The recording queue is configured as:

```python
RECORDING_QUEUE_FRAMES = 300
```

A fixed frame count produces radically different memory requirements across cameras.

### Calculated queue memory

| Resolution | Data format | 300 frames |
|---|---|---:|
| 640 × 512 | uint16 | 188 MiB |
| 1920 × 1200 | uint16 | 1.29 GiB |
| 1920 × 1200 | RGB uint8 | 1.93 GiB |
| 1920 × 1200 | float32 | 2.57 GiB |
| 4096 × 3000 | uint16 | 6.87 GiB |

These figures exclude all other allocations.

`VideoRecorder.add()` also copies the frame before discovering whether the queue is full.

### Implementation

Calculate the permissible queue length from the first incoming frame's `nbytes` and a configurable memory budget.

For example:

```python
queue_length = max(1, memory_budget // frame.nbytes)
```

Show recording health while recording:

```text
REC  00:04:23    34.8 fps    Buffer 28%    Dropped 0
```

Warn when the queue remains close to full.

### Location

- [config.py:131](code/src/config.py#L131)
- `code/src/core/saving.py:380–408`
- `code/src/gui/main_window.py:1035–1042`

### Trade-offs

A smaller queue tolerates shorter disk slowdowns. Making queue utilization visible allows users to select an appropriate recording rate.

---

## 18. Reduce unnecessary full-frame allocations in metric calculation

**Impact: Medium · Effort: Low · Confidence: High for allocation cost**

### Problem

The centroid calculation creates full coordinate grids:

```python
rows, cols = np.indices(weights.shape)
```

It then multiplies both grids by the image.

At 1920 × 1200, two int64 coordinate grids alone occupy roughly 35 MiB.

This happens repeatedly when metrics are being collected.

### Implementation

Calculate the same weighted centroid using one-dimensional projections:

```python
x_weights = weights.sum(axis=0, dtype=np.float64)
y_weights = weights.sum(axis=1, dtype=np.float64)

x = np.dot(np.arange(weights.shape[1]), x_weights) / total
y = np.dot(np.arange(weights.shape[0]), y_weights) / total
```

Verify numerical differences against representative beams, noisy images and ROI offsets.

The existing full-image median calculation may remain an important cost. Profile it before considering further changes.

### Location

- [acquisition.py:1705–1716](code/src/core/acquisition.py#L1705)
- `code/src/tests/test_acquisition.py`

### Trade-offs

Changing summation order can produce small numerical differences. The actual FPS benefit has not been benchmarked.

This is a good optimization candidate because the removed allocations are directly identifiable.

---

# 5. User experience and workflow simplification

## 19. Introduce task-oriented sidebar organization

**Impact: Medium–High · Effort: Medium**

### Motivation

The project TODO already recognizes sidebar organization as an issue.

The growing number of features creates a discoverability problem. Many controls are useful only during particular workflows.

I would organize the interface around what the user is currently doing.

### Proposed structure

```text
CAMERA
    Source
    Exposure / Gain
    Pixel size
    Camera averaging

IMAGE
    Colors and display range
    Background
    Orientation
    ROI

MEASUREMENT
    Gaussian fit
    D4σ / D80
    Measurement quality
    Alignment target

CAPTURE
    Snapshot
    Recording
    Data logging

ADVANCED
    Camera calibration
    Dead pixels
    Hardware-specific settings
    Performance
    Diagnostics
```

Move controls that affect only a particular plot into that plot's header or local menu.

Examples:

- Profile averaging belongs near the corresponding profile.
- History duration belongs near the metrics plot.
- 3D rendering controls belong in the 3D panel.
- M²-specific controls should remain in the M² panel.

Preserve the existing bottom-bar customization and shared controls.

### Implementation

Use the current sidebar components and collapsible sections. Avoid creating separate copies of the underlying setting for each location.

Start by removing controls from the global sidebar that already have a discoverable local equivalent.

### Location

- `code/src/gui/sidebar/`
- `code/src/gui/main_window.py`
- `code/src/gui/docks.py`
- `code/src/gui/plot_menus.py`
- `code/src/gui/bottom_bar.py`

### Trade-offs

Moving frequently used controls can disrupt existing users. Preserve layout restoration and keyboard shortcuts.

**This recommendation is based on source structure and documented functionality.** I did not inspect a live rendering, so I would validate the exact arrangement visually before implementing it.

---

## 20. Add a camera diagnostics and verification panel

**Impact: Medium–High · Effort: Medium**

### Motivation

The README honestly identifies several camera implementations as untested.

The TODO also contains open questions about Boson disconnection, WinCam, PointGrey, gain modes and hardware performance.

Currently, investigating these issues requires combining terminal output, camera settings files and source-level knowledge.

### Suggested panel

```text
Camera diagnostics

Backend              FlyCapture2
Device               Blackfly BFLY-U3-23S6M
Resolution           1920 × 1200
Reported format      Mono16
Received dtype       uint16
Observed range       184 … 52480
Configured 100%      65535
Acquisition rate     34.8 fps
Frame interval       28.7 ± 1.2 ms
Read failures        0
Dropped recordings   0

[Copy diagnostics]    [Run acquisition check]
```

Include a short verification workflow for experimental hardware:

- Connect and acquire frames.
- Verify shape, dtype and observed signal range.
- Check whether control writes succeed.
- Measure frame timing.
- Disconnect and reconnect.
- Report backend and SDK versions.

Hardware-setting changes should be explicit and restored afterward where supported.

### Implementation

Collect information from the existing `Camera`, `CameraHandler`, `Status` and recorder objects.

Generate a compact text report suitable for attaching to an issue. Make serial-number inclusion optional.

### Location

- `code/cameras/base.py`
- `code/src/core/acquisition.py`
- `code/src/core/state.py`
- `code/src/gui/sidebar/advanced.py`
- `code/src/gui/feedback.py`

### Trade-offs

The panel needs to distinguish hardware-reported, configured and observed values carefully. Many cameras cannot report every property.

This feature would be particularly valuable before distributing Camaconda to colleagues.

---

# 6. Developer experience and maintainability

## 21. Consolidate multi-frame capture behavior

**Impact: Medium–High · Effort: Medium**

### Problem

The acquisition loop currently implements several related capture mechanisms with different guarantees.

| Capture | Implementation characteristics |
|---|---|
| Background | Tracks acquisition conditions and uses dedicated averaging |
| Snapshot | Retains frame lists and collects metadata at completion |
| M² | Retains frame lists, calculates maximum and optionally writes TIFF |
| Diff reference | Uses incremental sums and rejects incompatible conditions |

The difference reference implementation already solves several problems that remain in snapshots and M².

### Implementation

Extract a small reusable frame accumulator responsible for:

- Frame count.
- Shape and measurement-state compatibility.
- Incremental sum.
- Optional maximum.
- Optional corrected-image sum.
- Completion and cancellation.

Keep output-specific behavior in the current snapshot, M² and Diff implementations.

I would avoid a generic measurement framework or a hierarchy of capture classes.

### Location

- `code/src/core/acquisition.py:245–288`
- `code/src/core/acquisition.py:710–928`
- `code/src/analysis/processing.py:707–711`

### Trade-offs

A shared implementation increases the consequences of mistakes. Introduce it while implementing recommendations 1, 2 and 5, with focused comparisons against existing results.

A separate refactoring project would provide less value.

---

## 22. Correct documentation and development configuration inconsistencies

**Impact: Medium · Effort: Low**

### Verified inconsistencies

| Location | Finding |
|---|---|
| `README.md:16` | Refers to the `Camaconda (No-Terminal)` shortcut |
| `code/pyapp/developer_settings.py:35–36` | Generates `Camaconda` and `Camaconda (Debug)` |
| README dead-pixel description | Describes per-camera-type persistence |
| `saving.camera_data_path()` | Uses individual camera calibration identity |
| `pyproject.toml` | Refers to the old `code/git_hooks/pre-commit` location in a comment |
| `.github/workflows/tests.yml:40` | Explicitly specifies `pyrefly-baseline.json`, which is absent from the reviewed checkout |
| `TODO.md` | Contains a large repeated exception traceback that obscures the actual task list |

The missing Pyrefly baseline is a configuration inconsistency. I have not established whether the pinned Pyrefly version fails or treats the missing baseline as empty.

### Implementation

- Correct the startup shortcut name.
- Update the camera calibration persistence description.
- Align Pyrefly invocation and documentation with the intended baseline policy.
- Replace the repeated traceback with a single concise issue description and representative traceback.
- Add an annotated screenshot of the real application showing an example beam.
- Distinguish hardware-tested support from documentation-derived support in the README introduction.

### Location

- `README.md`
- `TODO.md`
- `pyproject.toml`
- `.github/workflows/tests.yml`

### Trade-offs

Screenshots become outdated as the GUI evolves. One well-selected main-window image is sufficient initially.

---

# 7. Long-term opportunities

I would consider these after the acquisition and measurement integrity issues have been addressed.

## 23. Quantitative beam profile comparison and reproducible analysis reports

**Impact: High · Effort: High**

### Motivation

The existing Diff panel supports image comparison. M² and stability panels separately provide structured results.

A more comprehensive measurement comparison could answer questions such as:

- How did inserting an optical component change the beam?
- Has the beam moved since the previous alignment?
- Did compression or focusing improve the beam shape?
- How reproducible is the setup over multiple days?

### Implementation

Build on offline analysis and saved measurement configurations.

Compare two saved measurements:

| Metric | Reference | Current | Change |
|---|---:|---:|---:|
| D4σ major | 342 µm | 356 µm | +4.1% |
| D4σ minor | 301 µm | 305 µm | +1.3% |
| Ellipticity | 0.88 | 0.86 | −0.02 |
| Center X | 420 µm | 438 µm | +18 µm |
| Center Y | 201 µm | 194 µm | −7 µm |

Include:

- Side-by-side images with a common color scale.
- Normalized difference.
- Overlaid profiles.
- Settings compatibility warnings.
- Optional HTML report containing plots, metadata and results.

Use existing NumPy, Qt and plotting functionality.

### Location

- `code/src/core/diff_reference.py`
- `code/src/gui/diff_panel.py`
- `code/src/analysis/`
- `code/src/gui/screenshot.py`
- `code/src/core/saving.py`

### Trade-offs

Comparisons can become scientifically misleading when exposure, gain, calibration or imaging magnification differ.

A clear distinction between absolute, normalized and geometrically registered comparisons would be essential.

---

## 24. Multiple independent measurement ROIs

**Impact: High for specialized workflows · Effort: High**

### Motivation

The application currently centers its measurement workflow on one selected ROI.

Multiple measurement regions would enable:

- Two simultaneous beams.
- Reference and signal beam monitoring.
- Relative beam position.
- Multiple diffraction orders.
- Background monitoring in a separate image region.
- Relative intensity stability.

### Implementation

Start with two ROIs:

```text
ROI A — Signal
ROI B — Reference

Relative signal      A / B
Separation           423.2 µm
Horizontal offset    417.1 µm
Vertical offset       71.6 µm
```

Reuse the existing ROI measurements and expose only a subset of metrics initially:

- Mean.
- Sum.
- Maximum.
- Centroid.
- Relative displacement.

Keep Gaussian fitting optional per region.

### Location

- `code/src/core/state.py`
- `code/src/core/acquisition.py`
- `code/src/gui/image_view.py`
- `code/src/gui/roi_view.py`
- `code/src/gui/plots.py`
- `code/src/core/data_log.py`

### Trade-offs

This affects many assumptions throughout the GUI, persistence, coordinate handling and fitting pipeline.

I would implement it only after confirming that simultaneous multi-beam analysis is a recurring requirement.

---

# 8. Design decisions I would challenge

## 8.1 Calling camera intensity “power”

The application consistently uses terminology such as:

- Power scale.
- Power warning.
- ROI power.
- Power over time.

The implementation maps camera counts to percentages using configured zero and full-scale levels.

That quantity represents a normalized camera signal. It does not independently establish absolute optical power.

Exposure, gain, detector response and beam area affect the relationship.

I would use clearer labels where ambiguity matters.

| Current wording | Suggested wording |
|---|---|
| Max power | Peak signal [%] |
| Power warning | High signal warning |
| ROI mean power | ROI mean signal [%] |
| ROI sum power | Integrated ROI signal |
| Camera power scale | Camera signal scale |

**Impact: Medium · Effort: Low**

**Location:** `PowerScale`, GUI labels, CSV headings and documentation.

**Trade-off:** Existing users and analysis scripts may depend on the terminology. Preserve internal identifiers and existing CSV compatibility where possible.

## 8.2 Expanding camera support before validating existing backends

Camaconda already supports a broad collection of camera families.

Several have limited physical verification.

I would prioritize:

1. Boson.
2. PointGrey / Blackfly.
3. WinCam.
4. The most commonly used additional cameras.

Confirm acquisition, bit depth, units, exposure behavior, disconnects, reconnects and calibration identity.

The diagnostics panel in recommendation 20 would make this much easier.

**Impact: High · Effort: Medium–High**

**Trade-off:** Physical validation depends on hardware availability.

## 8.3 Treating displayed fits and captured measurements as interchangeable

The asynchronous fit pipeline is appropriate for responsive live display.

However, `snapshot_info()` obtains the currently shared fit result. That fit may describe a previous frame or a different averaging window from the saved snapshot.

For example, a moving beam can produce an image showing one position and embedded Gaussian parameters describing an earlier one.

I would distinguish between:

- Latest live fit.
- Fit calculated from the saved image.

For snapshots intended for quantitative analysis, offer an asynchronous fit of the exact saved measurement, or explicitly label the existing fit with its originating frame and age.

**Impact: High · Effort: Medium**

**Location:** `acquisition.py:930–969`, `FitJob`, `FitLoop`, `saving.py`.

**Trade-offs:** Exact-image fitting increases snapshot processing time and needs the applicable fit settings to be preserved.

---

# 9. What I would explicitly avoid

These changes would currently have a poor benefit-to-cost ratio.

| Proposal | Reason to defer |
|---|---|
| Complete architectural rewrite | The current separation of acquisition, analysis, backends and GUI is fundamentally sound |
| Replacing PySide6 or pyqtgraph | No demonstrated framework limitation justifies the migration |
| General plugin framework | The existing camera abstraction and camera template already provide meaningful extensibility |
| GPU acceleration throughout the application | Several identifiable allocation and averaging problems should be addressed first |
| Further camera SDK integrations | Existing experimental backends need validation |
| Machine-learning beam detection | Current analytical methods already address most intended measurements |
| Database-backed measurement storage | TIFF, JSON and CSV fit the current scientific workflow and remain easily accessible |
| More global sidebar controls | Existing functionality already creates substantial UI complexity |
| A generic numerical quality score | A score can conceal the distinct reasons that measurements become unreliable |
| Automatically fitting every frame | The existing demand-driven analysis approach is valuable and should be preserved |

---

# 10. Recommended development roadmap

## Phase 1 — Measurement correctness and reliability

- Fix invalid ellipse rendering.
- Correct M² saturation detection.
- Prevent repeated CSV measurements.
- Handle exposure and gain transitions.
- Correct distinct M² position counting.
- Detect unsuccessful image writes.
- Restore preferences per physical camera.
- Prevent incompatible recording continuations.

## Phase 2 — Performance and reproducibility

- Introduce incremental frame accumulation.
- Bound recording memory.
- Preserve actual frame timing.
- Associate snapshots with their actual measurement results.
- Reduce centroid allocations.
- Add measurement-quality diagnostics.

## Phase 3 — Daily laboratory workflow

- Introduce offline analysis and playback.
- Add beam alignment targets.
- Add named measurement configurations.
- Implement camera diagnostics.
- Simplify sidebar organization.

## Phase 4 — Advanced measurement capabilities

- Automatic event capture.
- Comparative measurement reports.
- Multiple measurement ROIs.

---

# 11. Ranked recommendations

Ranking considers practical benefit, implementation cost, risk and relevance to Camaconda's existing workflows.

**Effort estimates are relative engineering estimates, not measured development times.** High-impact hardware features may rank lower when their benefit depends on specialized equipment.

| Rank | Recommendation | Category | Impact | Effort |
|---:|---|---|---|---|
| **1** | **Handle exposure and gain transitions correctly** | Existing problem | High | Medium |
| **2** | **Detect M² saturation before averaging** | Existing problem | High | Low–Medium |
| **3** | **Prevent stale CSV measurements** | Existing problem | High | Low–Medium |
| **4** | **Fix invalid Gaussian ellipse rendering** | Quick win | High | Low |
| **5** | **Replace capture frame lists with incremental accumulation** | Existing problem | High | Medium |
| 6 | Store preferences per physical camera | Existing problem | High | Low–Medium |
| 7 | Correct repeated-position M² coverage | Quick win | Medium–High | Low |
| 8 | Detect unsuccessful image writes | Quick win | Medium–High | Low |
| 9 | Bound recording memory and show queue health | Quick win | High | Low–Medium |
| 10 | Prevent incompatible recording continuations | Existing problem | High | Medium |
| 11 | Associate snapshot fits with saved images | Existing problem | High | Medium |
| 12 | Offline analysis and TIFF playback | High-value feature | High | Medium–High |
| 13 | Measurement quality indicator | High-value feature | High | Medium |
| 14 | Beam alignment target and displacement | High-value feature | High | Medium |
| 15 | Per-frame recording timing and metadata | High-value feature | High | Medium |
| 16 | Reduce centroid memory allocations | Quick win | Medium | Low |
| 17 | Correct documentation and configuration inconsistencies | Quick win | Medium | Low |
| 18 | Improve camera identification and pairing | Existing problem | High | Medium–High |
| 19 | Camera diagnostics and verification panel | High-value feature | Medium–High | Medium |
| 20 | Consolidate multi-frame capture behavior | Developer improvement | Medium–High | Medium |
| 21 | Validate existing physical camera backends | Reliability | High | Medium–High |
| 22 | Clarify signal versus optical power terminology | Quick win | Medium | Low |
| 23 | Automatic event capture with pre-trigger history | High-value feature | High | Medium–High |
| 24 | Named measurement configurations | High-value feature | Medium–High | Medium |
| 25 | Task-oriented sidebar organization | Usability | Medium–High | Medium |
| 26 | Quantitative comparison and measurement reports | Long-term | High | High |
| 27 | Multiple independent measurement ROIs | Long-term | High | High |

## The five improvements I would personally prioritize

| Priority | Improvement | Why |
|---:|---|---|
| **1** | Exposure and gain consistency | Protects almost every quantitative measurement workflow |
| **2** | Correct M² saturation detection | Prevents potentially invalid beam propagation results |
| **3** | Reliable timestamped CSV measurements | Makes long-term monitoring scientifically trustworthy |
| **4** | Robust Gaussian overlay rendering | Addresses an actual reported failure with relatively little implementation work |
| **5** | Incremental frame accumulation | Removes a major memory bottleneck and improves several acquisition workflows simultaneously |

**My first entirely new feature would be offline analysis and recording playback.** It would make practically every existing analysis capability useful after the experiment has finished.

Camaconda already has enough functionality to be a genuinely useful laboratory instrument. The next substantial improvement is ensuring that its measurements remain reliable, understandable and reproducible under imperfect real-world conditions.

---

**Review limitations:** No physical camera validation, runtime profiling, GUI rendering, automated test execution or CI reproduction was performed. The memory figures are calculated estimates. I observed an unrelated untracked `.gitleaksignore` appearing during the review and left it untouched. No source files, documentation, configuration, local changelog or test files were changed.
