# Camaconda changelog

## Unreleased

### 2026-12-14

- The default color map shows its top 1% in white. Saturation highlighting also uses white.
- PyApp sets the main window icon automatically. The bars and Metrics report ROI sum in k%.

- Thinner beam contours and fitted ellipses leave more of the camera image visible.

- An implausible fit (no clear beam) hides the fit overlay without a warning; a warning
  now means a plausible fit failed to draw.
- Display → Saturated at [%] sets the level from which "Highlight saturated pixels"
  colors a pixel; it defaults to 99 %.
- Removed the Alignment, Offline and Calc tabs. Saved TIFFs can still be compared under
  Diff → Compare saved TIFFs….
- Coordinates now count from the bottom-left corner with y increasing upward, in the image
  edge labels, the bar readouts and the Metrics plots. Edge coordinates are labeled on the
  bottom and left edges and are on by default.
- "Signal" is called "power" again throughout (camera power in % of the camera range).
- Top bar shows the fit center, fit widths and the new Measurement quality readout (short
  problems, details on hover) by default. The bottom bar shows ROI max/mean/sum in one compact
  readout, camera FPS and fit FPS. Measure and zoom buttons are off by default. Bars use 11 pt.
- Each bar readout has its own hover text. Camera FPS turns red when processing, not the
  camera, limits the frame rate, with the reason on hover. "Near fit limit" appears only on
  bars that show fit readouts.
- Metrics is a sidebar section of its own with the maximum redraw rate and the achieved rate,
  the y-axis side (left, right or both; default right) and the plot choices (peak pixel
  plots off by default). Its tab header is ordered by use; "Reset all" is "Reset";
  "Record while minimized" is "Record while not shown".
- Metrics y ranges change only when the data needs it, so axes and grid no longer flicker.
  Max and min lines are bolder and colored. Arrange prefers columns of equal length.
- Tab order: Metrics second, 3D (renamed from 3D Height Map) before M². Tabs show a
  description on hover. The hidden-tabs button sits right after the tabs.
- Zoomed is the default analyzed region; the image tab is called Zoomed Image then.
  Beam contours at 50 % and 13.5 % are on by default.
- "Colors" is "Color map". "Match signal bar to image colors" is a Power bar colors dropdown
  that explains both options.
- New Important section at the top of the sidebar with frequently used settings; choose
  them under Advanced → Interface → Important settings….
- Dead pixels are marked with Ctrl+Alt+click. Show Correction… displays the current frame
  before and after correction and their difference.
- Raw TIFF recordings also save a color MP4 by default (Capture → Also save a color MP4).
- New Advanced → Disable high power messages; "Disable high power banner for this camera"
  no longer silences the messages.
- Messages has a Wrap button (off by default). Ctrl+H no longer toggles the sidebar.
- Warnings and problems in Messages no longer get their own date prefix; the launcher's
  print prefix and postfix settings decide the time stamps.
- Removed the measurement quality block from the sidebar.
- The Captures shortcut and jump list entry show a camera folder symbol
  (`code/pyapp/icons/folder_symbol.png`).
- README rewritten, including how to convert a raw TIFF recording to MP4.
