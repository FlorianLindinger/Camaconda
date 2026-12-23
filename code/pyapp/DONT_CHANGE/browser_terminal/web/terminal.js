// The browser terminal page: xterm.js connected to host.py over a WebSocket.
// Output arrives as binary messages (UTF-8 with VT sequences, decoded by xterm.js); everything
// else is small JSON messages {t: ...}. Keys follow Windows Terminal: Ctrl+C copies a selection
// (otherwise it interrupts), Ctrl+V pastes, right-click copies or pastes like the classic console.
// Ctrl+F searches, Ctrl+S saves the output; file paths with a line number open in the editor.
(() => {
  "use strict";
  const config = JSON.parse(document.getElementById("config").textContent);
  const runStatus = document.getElementById("run-status");
  let applicationStatus = "running";
  const updateStatus = (status) => {
    const labels = { running: "Running", success: "Finished", failure: "Failed", keyboard_interrupt: "Interrupted" };
    if (!labels[status]) return;
    applicationStatus = status;
    runStatus.className = status;
    runStatus.textContent = labels[status];
  };
  const notice = document.getElementById("notice");
  const favicon = document.getElementById("favicon");
  const DEFAULT_FONT_SIZE = config.font.size;
  // The rest of browser_terminal/settings.py (host.complete_config); fallbacks for an older host.
  const options = Object.assign(
    { cursorStyle: "block", cursorBlink: true, minFont: 6, maxFont: 72, zoomStep: 1.15, pinchSpeed: 1,
      fastScroll: 5, scrollback: 9001, highlight: true, follow: true, frontOnInput: false, notifyEveryMs: 1000,
      resources: false },
    config.options || {},
  );

  // The host finds this window by this title, then sends "ready"; only then the real one is shown.
  // "attention" puts a dot in front while something happened that the user has not seen yet.
  let windowFound = false;
  let title = config.title;
  let attention = false;
  let progressText = ""; // "42% " while the program reports progress
  document.title = config.marker;
  let endMark = ""; // \u2713 or \u2717 once the program has ended
  const applyTitle = () => {
    if (windowFound) document.title = (attention ? "\u25CF " : "") + endMark + progressText + title;
  };
  const showTitle = (text) => {
    title = text || config.title;
    applyTitle();
  };

  const term = new Terminal({
    scrollback: options.scrollback, // settings.py SCROLLBACK_LINES
    fontFamily: config.font.family,
    fontSize: DEFAULT_FONT_SIZE,
    cursorBlink: options.cursorBlink,
    cursorStyle: options.cursorStyle,
    // xterm.js scrolls 1x by default, which feels much slower than a console window; Alt+wheel scrolls faster still.
    scrollSensitivity: config.scroll,
    fastScrollSensitivity: options.fastScroll,
    // The search add-on highlights all matches with decorations, a "proposed" xterm.js API.
    allowProposedApi: true,
    theme: config.theme,
    // Tells xterm.js that ConPTY owns line wrapping and repaints, which keeps reflow correct.
    windowsPty: { backend: "conpty", buildNumber: config.windowsBuild },
  });
  const fit = new FitAddon.FitAddon();
  const search = new SearchAddon.SearchAddon();
  term.loadAddon(fit);
  term.loadAddon(search);
  term.loadAddon(new WebLinksAddon.WebLinksAddon());
  term.open(document.getElementById("terminal"));

  // ------------------------------------------------------------ text selection

  // xterm.js selects a rectangular grid even after a line's text has ended. Clip its native
  // highlight per visible row; keep its selection model, dragging, search, and copying intact.
  const selectionScreen = term.element.querySelector(".xterm-screen");
  const selectionLayer = selectionScreen.querySelector(".xterm-selection");
  let selectionFrame = 0;
  const drawTextSelection = () => {
    selectionFrame = 0;
    const range = term.getSelectionPosition();
    const buffer = term.buffer.active;
    if (!range || buffer.type !== "normal" || term.element.classList.contains("column-select")) {
      selectionLayer.style.clipPath = "";
      return;
    }
    const size = selectionScreen.getBoundingClientRect();
    const cellWidth = size.width / term.cols;
    const cellHeight = size.height / term.rows;
    const first = Math.max(range.start.y, buffer.viewportY);
    const last = Math.min(range.end.y, buffer.viewportY + term.rows - 1);
    const rectangles = [];
    for (let row = first; row <= last; row++) {
      const line = buffer.getLine(row);
      if (!line) continue;
      let textEnd = 0;
      // Buffer cells, rather than string length, keep double-width and combining characters aligned.
      for (let column = Math.min(term.cols, line.length) - 1; column >= 0; column--) {
        const cell = line.getCell(column);
        if (cell && /\S/u.test(cell.getChars())) {
          textEnd = column + cell.getWidth();
          break;
        }
      }
      const start = row === range.start.y ? range.start.x : 0;
      const end = Math.min(textEnd, row === range.end.y ? range.end.x : term.cols);
      if (end <= start) continue;
      const x = start * cellWidth;
      const y = (row - buffer.viewportY) * cellHeight;
      const width = (end - start) * cellWidth;
      rectangles.push(`M${x},${y}h${width}v${cellHeight}h${-width}Z`);
    }
    selectionLayer.style.clipPath = rectangles.length ? `path("${rectangles.join(" ")}")` : "inset(100%)";
  };
  const scheduleSelection = () => {
    if (!selectionFrame) selectionFrame = requestAnimationFrame(drawTextSelection);
  };
  term.onSelectionChange(scheduleSelection);
  term.onScroll(() => term.hasSelection() && scheduleSelection());
  term.onResize(() => term.hasSelection() && scheduleSelection());
  term.onRender(() => term.hasSelection() && scheduleSelection());

  const setColors = (colors) => {
    const scrollbar = {
      scrollbarSliderBackground: "#88888888",
      scrollbarSliderHoverBackground: "#888888bb",
      scrollbarSliderActiveBackground: "#888888dd",
    };
    const theme = Object.assign(scrollbar, config.theme, colors || {});
    term.options.theme = theme;
    document.documentElement.style.setProperty("--bg", theme.background);
    document.documentElement.style.setProperty("--fg", theme.foreground);
  };
  setColors({});

  const showNotice = (text, kind = "") => {
    notice.textContent = text;
    notice.className = kind;
    notice.hidden = !text;
  };

  // ------------------------------------------------------------ notifications
  //
  // Only while the user looks elsewhere (another tab, window or program): a desktop notification
  // if the browser allows it, and always a dot in the tab title until the tab is in front again.

  const NOTIFY_END = "browser-terminal-notify-end";
  const notifyEnd = document.getElementById("notify-end");
  const notifyNext = document.getElementById("notify-next");
  const notifyEvery = document.getElementById("notify-every");
  const notifyButton = document.getElementById("view-button");
  try {
    notifyEnd.checked = localStorage.getItem(NOTIFY_END) === "1";
  } catch (error) {
    // Storage blocked (private window): the switch starts off.
  }
  const away = () => document.hidden || !document.hasFocus();
  // After a new size reaches the pseudoconsole (window resized, zoom settled), the console redraws
  // the screen: output too, but nothing the program printed. It does not light up or notify.
  const REPAINT_MS = 700; // the host waits 150 ms for the size to settle, then the redraw follows
  let resizedAt = 0;
  const repainting = () => Date.now() - resizedAt < REPAINT_MS;
  // renotify: a notification replacing one still on screen alerts again (sound, popup) instead of
  // updating silently; wanted for each output when notifying on every output.
  const notify = (text, renotify = false) => {
    if (!away()) return;
    attention = true;
    applyTitle();
    if (window.Notification && Notification.permission === "granted") {
      const shown = new Notification(title, { body: text, icon: favicon.href, tag: "browser-terminal", renotify });
      shown.onclick = () => {
        // window.focus() switches to this tab; the host raises the browser window itself,
        // which a page cannot do when another program is in front.
        window.focus();
        send({ t: "front" });
        term.focus();
        shown.close();
      };
    }
  };
  const seen = () => {
    if (!attention) return;
    attention = false;
    applyTitle();
  };
  window.addEventListener("focus", seen);
  document.addEventListener("visibilitychange", () => !document.hidden && document.hasFocus() && seen());
  const askPermission = () => {
    if (!window.Notification || Notification.permission !== "default") return;
    Notification.requestPermission().then(() => {
      document.getElementById("notify-blocked").hidden = Notification.permission !== "denied";
    });
  };
  const showArmed = () =>
    notifyButton.classList.toggle("armed", notifyEnd.checked || notifyNext.checked || notifyEvery.checked);
  notifyEnd.addEventListener("change", () => {
    try {
      localStorage.setItem(NOTIFY_END, notifyEnd.checked ? "1" : "0");
    } catch (error) {
      // Not remembered, but on for this page.
    }
    if (notifyEnd.checked) askPermission();
    showArmed();
  });
  let armedAt = 0;
  notifyNext.addEventListener("change", () => {
    armedAt = Date.now();
    if (notifyNext.checked) askPermission();
    showArmed();
  });
  // Every output: deliberately not remembered, so a later start does not begin with a stream of
  // notifications nobody asked for this time.
  const EVERY_COOLDOWN_MS = options.notifyEveryMs;
  let lastEveryAt = 0;
  let everyTimer = 0;
  const notifyEveryNow = () => {
    everyTimer = 0;
    lastEveryAt = Date.now();
    notify("New output.", true);
  };
  notifyEvery.addEventListener("change", () => {
    armedAt = Date.now();
    clearTimeout(everyTimer);
    everyTimer = 0;
    if (notifyEvery.checked) askPermission();
    showArmed();
  });
  document.getElementById("notify-blocked").hidden = !(window.Notification && Notification.permission === "denied");
  showArmed();
  let endAnnounced = false;
  const onOutput = () => {
    // The echo of what was just typed while switching it on is not "the next output".
    if (Date.now() - armedAt <= 500 || repainting()) return;
    if (notifyNext.checked) {
      notifyNext.checked = false;
      showArmed();
      notify("New output.");
      lastEveryAt = Date.now(); // this one counts for the cooldown too: no second popup right after
      return;
    }
    // At most one notification per cooldown. Output during the cooldown is announced once when it
    // ends (not dropped), so the last burst of a run is never missed; further output in the same
    // cooldown joins that pending notification.
    if (notifyEvery.checked && !everyTimer) {
      const wait = lastEveryAt + EVERY_COOLDOWN_MS - Date.now();
      if (wait <= 0) notifyEveryNow();
      else everyTimer = setTimeout(notifyEveryNow, wait);
    }
  };

  // ------------------------------------------------------------ view options (remembered)

  const VIEW = "browser-terminal-view";
  const optHighlight = document.getElementById("opt-highlight");
  const optFollow = document.getElementById("opt-follow");
  const optFront = document.getElementById("opt-front");
  const optResources = document.getElementById("opt-resources");
  const resources = document.getElementById("resources");
  const optWrap = document.getElementById("opt-wrap");
  const optPrintPrefix = document.getElementById("opt-print-prefix");
  const optInputPrefix = document.getElementById("opt-input-prefix");
  for (const id of ["print-prefix-control", "input-prefix-control"]) {
    document.getElementById(id).hidden = !config.prefix_controls;
  }
  // settings.py's defaults, until the user changes a switch in this browser.
  optHighlight.checked = options.highlight;
  optFollow.checked = options.follow;
  optFront.checked = options.frontOnInput;
  optResources.checked = options.resources;
  optWrap.checked = config.wrap_output !== false;
  try {
    const saved = JSON.parse(localStorage.getItem(VIEW) || "{}");
    if (typeof saved.highlight === "boolean") optHighlight.checked = saved.highlight;
    if (typeof saved.follow === "boolean") optFollow.checked = saved.follow;
    if (typeof saved.front === "boolean") optFront.checked = saved.front;
    if (typeof saved.resources === "boolean") optResources.checked = saved.resources;
    if (typeof saved.wrap === "boolean") optWrap.checked = saved.wrap;
    if (typeof saved.printPrefix === "boolean") optPrintPrefix.checked = saved.printPrefix;
    if (typeof saved.inputPrefix === "boolean") optInputPrefix.checked = saved.inputPrefix;
  } catch (error) {
    // Defaults.
  }
  // The host brings the browser window to the front (a page cannot) and measures CPU and
  // memory only while they are shown; it needs to know.
  const sendPreferences = () => send({ t: "p", frontOnInput: optFront.checked, resources: optResources.checked,
    printPrefix: optPrintPrefix.checked, inputPrefix: optInputPrefix.checked });
  for (const option of [optHighlight, optFollow, optFront, optResources, optWrap, optPrintPrefix, optInputPrefix]) {
    option.addEventListener("change", () => {
      try {
        localStorage.setItem(
          VIEW,
          JSON.stringify({ highlight: optHighlight.checked, follow: optFollow.checked, front: optFront.checked, resources: optResources.checked, wrap: optWrap.checked,
            printPrefix: optPrintPrefix.checked, inputPrefix: optInputPrefix.checked }),
        );
      } catch (error) {
        // Not remembered, but on for this page.
      }
      sendPreferences();
      if (option === optResources && !optResources.checked) resources.hidden = true;
      if (option === optWrap) {
        resizeTerminal();
        document.getElementById("wrap-button").setAttribute("aria-pressed", String(optWrap.checked));
      }
    });
  }

  // The toolbar button and gear checkbox share the same saved preference and resize path.
  const wrapButton = document.getElementById("wrap-button");
  const showWrapState = () => wrapButton.setAttribute("aria-pressed", String(optWrap.checked));
  showWrapState();
  wrapButton.addEventListener("click", () => optWrap.click());

  // ------------------------------------------------------------ touchpad scrolling

  // Accumulate fractional touchpad deltas before scrolling whole terminal rows. Updating only
  // once per frame avoids a viewport/layout update for every tiny wheel event.
  let scrollRevision = 0;
  let scrollFrame = 0;
  let scrollPixels = 0;
  let scrollRows = 0;
  let partialRow = 0;
  const scrollBy = (pixels, wholeRows) => {
    scrollRevision += 1;
    scrollPixels += pixels;
    scrollRows += wholeRows;
    if (scrollFrame) return;
    scrollFrame = requestAnimationFrame(() => {
      scrollFrame = 0;
      const screen = term.element.querySelector(".xterm-screen");
      const rowHeight = screen.getBoundingClientRect().height / term.rows;
      partialRow += scrollRows + (rowHeight > 0 ? scrollPixels / rowHeight : 0);
      scrollPixels = 0;
      scrollRows = 0;
      const rows = Math.trunc(partialRow);
      partialRow -= rows;
      if (rows) term.scrollLines(rows);
    });
  };
  const terminalArea = document.getElementById("terminal");
  const wheelScroll = (event) => {
    // Ctrl+wheel belongs to zoom. Leave application mouse reporting and alternate screens
    // to xterm.js so interactive console programs still receive their own wheel input.
    if (event.ctrlKey || event.shiftKey || !event.deltaY) return;
    if (term.modes.mouseTrackingMode !== "none" || term.buffer.active.type !== "normal") return;
    event.preventDefault();
    event.stopPropagation();
    const distance = event.deltaY * config.scroll * (event.altKey ? options.fastScroll : 1);
    if (event.deltaMode === 0) scrollBy(distance, 0);
    else scrollBy(0, distance * (event.deltaMode === 2 ? term.rows : 1));
  };
  // Capturing: the scroll area inside xterm.js 6 would otherwise take the event first, and its
  // attachCustomWheelEventHandler is not asked before that.
  terminalArea.addEventListener("wheel", wheelScroll, { capture: true, passive: false });

  // xterm.js 6 does not scroll by touch. Moving sideways and pinching stay with the browser
  // (touch-action in index.html).
  let touchY = null;
  const touchStart = (event) => {
    touchY = event.touches.length === 1 ? event.touches[0].clientY : null;
  };
  terminalArea.addEventListener("touchstart", touchStart, { passive: true });
  terminalArea.addEventListener("touchend", touchStart, { passive: true });
  terminalArea.addEventListener(
    "touchmove",
    (event) => {
      if (touchY === null || event.touches.length !== 1 || term.buffer.active.type !== "normal") return;
      scrollBy(touchY - event.touches[0].clientY, 0);
      touchY = event.touches[0].clientY;
    },
    { passive: true },
  );

  // New output: light up the lines it touched for a moment (a decoration that fades out), and
  // either follow it to the bottom or keep the view where the user is reading.
  const MAX_FRESH = 60; // with output pouring in, older highlights simply end early
  const fresh = [];
  const highlight = (from, to) => {
    const buffer = term.buffer.active;
    const marker = term.registerMarker(from - (buffer.baseY + buffer.cursorY));
    if (!marker) return;
    const decoration = term.registerDecoration({ marker, width: term.cols, height: to - from + 1, layer: "bottom" });
    if (!decoration) return marker.dispose();
    decoration.onRender((element) => element.classList.add("fresh"));
    const entry = { marker, decoration };
    fresh.push(entry);
    while (fresh.length > MAX_FRESH) {
      const old = fresh.shift();
      old.decoration.dispose();
      old.marker.dispose();
    }
    setTimeout(() => {
      const index = fresh.indexOf(entry);
      if (index >= 0) fresh.splice(index, 1);
      decoration.dispose();
      marker.dispose();
    }, 1500);
  };
  // What the user types comes back as output too (the console echoes it). Only what the program
  // prints lights up: shortly after a key press, the line typed on is left out (the echo, and the
  // line break of Enter); other lines the output reaches, such as the program's answer, light up.
  const ECHO_MS = 250;
  let keyAt = 0;
  let typedRow = -1;
  const writeOutput = (data, isHistory) => {
    const buffer = term.buffer.active;
    const viewTop = buffer.viewportY;
    const follow = optFollow.checked && viewTop === buffer.baseY;
    const revision = scrollRevision;
    const from = buffer.baseY + buffer.cursorY;
    const typed = Date.now() - keyAt < ECHO_MS;
    const repaint = repainting();
    term.write(data, () => {
      const after = term.buffer.active;
      let to = after.baseY + after.cursorY;
      if (after.cursorX === 0 && to > from) to -= 1; // the line break alone does not count
      let first = Math.min(from, to);
      const last = Math.max(from, to);
      if (typed && first === typedRow) first += 1;
      if (!isHistory && !repaint && optHighlight.checked && after.type === "normal" && first <= last) {
        highlight(first, last);
      }
      // A wheel movement during an asynchronous write takes priority over its old viewport.
      if (revision !== scrollRevision) return;
      if (follow) term.scrollToBottom();
      else if (!isHistory && after.viewportY !== viewTop) term.scrollToLine(viewTop);
    });
  };

  // ------------------------------------------------------------ connection

  let socket = null;
  let ended = false;
  // A browser owns this dialog: custom text and an unconditional block are unavailable.
  // Browsers may suppress it without prior page interaction. Reload/navigation also triggers it.
  window.addEventListener("beforeunload", (event) => {
    if (!ended && config.confirm_on_close === "prompt") {
      event.preventDefault();
      event.returnValue = "";
    }
  });
  const send = (message) => {
    if (socket && socket.readyState === WebSocket.OPEN) socket.send(JSON.stringify(message));
  };
  const sendSize = () => {
    resizedAt = Date.now();
    send({ t: "r", c: term.cols, r: term.rows });
  };

  const handleControl = (message) => {
    switch (message.t) {
      case "front":
        window.focus();
        term.focus();
        break;
      case "hello":
        if (message.status) updateStatus(message.status);
        if (message.title) showTitle(message.title);
        if (message.info) config.info = message.info;
        showInfo({ started: message.started || 0 });
        setColors(message.colors);
        if (message.iconVersion) favicon.href = "icon?v=" + message.iconVersion;
        if (message.ready) {
          windowFound = true;
          applyTitle();
        }
        break;
      case "ready":
        windowFound = true;
        applyTitle();
        break;
      case "status":
        updateStatus(message.status);
        break;
      case "icon":
        favicon.href = message.url || "icon?v=" + message.v;
        break;
      case "title":
        showTitle(message.title);
        break;
      case "colors":
        setColors(message.colors);
        break;
      case "input":
        // The program waits for input; the host brings the window forward if wanted.
        if (away()) {
          attention = true;
          applyTitle();
        }
        break;
      case "notify":
        // The program's own report of how it ended (sent by the launcher, see ui.py).
        endAnnounced = true;
        if (notifyEnd.checked) notify(message.text);
        break;
      case "clear":
        clearOutput();
        break;
      case "started":
        showInfo({ started: message.at });
        break;
      case "info":
        config.info = message.info;
        showInfo({});
        break;
      case "resources":
        showResources(message);
        break;
      case "exit":
        ended = true;
        resources.hidden = true;
        showProgress(0, 0);
        if (applicationStatus === "running") updateStatus(message.code === 0 ? "success" : "failure");
        showInfo({ ended: message.at, code: message.code });
        endMark = message.code === 0 ? "\u2713 " : "\u2717 ";
        applyTitle();
        if (notifyEnd.checked && !endAnnounced) notify(endText(message.code) + ".");
        // Like a console window: it closes when its program has ended. A browser only lets a
        // page close a window or tab that holds nothing else, so the notice stays otherwise.
        window.close();
        setTimeout(
          () => showNotice(endText(message.code) + ". You can close this window.", message.code === 0 ? "success" : "failure"),
          300,
        );
        break;
    }
  };

  // "CPU 12% \u00b7 340 MB \u00b7 I/O 1.2 MB/s" from the host's sample (resources.py); rates need two samples.
  const bytes = (value) => {
    const units = ["B", "KB", "MB", "GB", "TB"];
    let unit = 0;
    while (value >= 1000 && unit < units.length - 1) {
      value /= 1000;
      unit += 1;
    }
    return (unit && value < 10 ? value.toFixed(1) : Math.round(value)) + " " + units[unit];
  };
  const showResources = (usage) => {
    if (!optResources.checked || ended) return;
    const parts = [];
    if (typeof usage.cpu === "number") parts.push("CPU " + Math.round(usage.cpu) + "%");
    if (typeof usage.memory === "number") parts.push(bytes(usage.memory));
    if (typeof usage.io === "number") parts.push("I/O " + bytes(usage.io) + "/s");
    resources.textContent = parts.join(" \u00b7 ");
    const count = usage.processes === 1 ? "1 process" : usage.processes + " processes";
    resources.title = "The program and everything it started (" + count + "): CPU of all cores, " +
      "private memory, and bytes read and written per second (files, pipes, network).";
    resources.hidden = parts.length === 0;
  };

  let history = true; // the first output after connecting is the replay of what was printed before
  const connect = () => {
    socket = new WebSocket("ws://" + location.host + location.pathname.replace(/[^/]*$/, "") + "ws");
    socket.binaryType = "arraybuffer";
    socket.onopen = () => {
      showNotice("");
      resizeTerminal();
      sendSize();
      sendPreferences();
      setTimeout(() => (history = false), 1000);
    };
    socket.onmessage = (event) => {
      if (typeof event.data === "string") {
        handleControl(JSON.parse(event.data));
      } else {
        writeOutput(new Uint8Array(event.data), history);
        if (!history) onOutput();
      }
    };
    socket.onclose = () => {
      socket = null;
      if (!ended) {
        showNotice("The connection to the program was lost.");
        if (applicationStatus === "running") {
          runStatus.className = "keyboard_interrupt";
          runStatus.textContent = "Disconnected";
        }
      }
    };
  };

  term.onData((data) => {
    keyAt = Date.now();
    typedRow = term.buffer.active.baseY + term.buffer.active.cursorY;
    send({ t: "i", d: data });
  });
  term.onBinary((data) => send({ t: "b", d: data }));
  term.onResize(sendSize);
  term.onTitleChange(showTitle);

  // ------------------------------------------------------------ size and zoom

  // The new size reaches xterm.js and the pseudoconsole only once zooming or dragging the window
  // edge has paused. Both rewrap the lines on every size change, ConPTY by repainting the screen;
  // a burst of sizes (a touchpad pinch sends dozens a second) makes those repaints land on
  // a different size than they were made for, which duplicates or garbles printed lines.
  const SETTLE_MS = 150;
  // Keep xterm and ConPTY at the same width. With wrapping off, a wider screen retains
  // long lines for horizontal scrolling instead of disabling autowrap and losing text.
  // 1,000 columns is the pseudoconsole host's existing maximum, not an unlimited line buffer.
  const resizeTerminal = () => {
    const dimensions = fit.proposeDimensions();
    if (!dimensions) return;
    const columns = optWrap.checked ? Math.min(1000, Math.max(2, dimensions.cols)) : 1000;
    term.resize(columns, Math.max(2, dimensions.rows));
    if (optWrap.checked) document.getElementById("terminal").scrollLeft = 0;
  };
  let fitTimer = 0;
  const scheduleFit = () => {
    clearTimeout(fitTimer);
    fitTimer = setTimeout(resizeTerminal, SETTLE_MS);
  };
  new ResizeObserver(scheduleFit).observe(document.getElementById("terminal"));

  // Zoom changes the font, not the page, so the terminal stays sharp and gets more columns.
  // The wanted size is kept as a fraction and applied at most once per frame: every font change
  // makes xterm.js measure and redraw everything, and a pinch sends far more events than frames.
  // The columns follow when the zoom settles.
  const MIN_FONT = options.minFont;
  const MAX_FONT = options.maxFont;
  let fontTarget = term.options.fontSize;
  let zoomFrame = 0;
  const zoom = (size) => {
    fontTarget = Math.max(MIN_FONT, Math.min(MAX_FONT, size));
    if (zoomFrame) return;
    zoomFrame = requestAnimationFrame(() => {
      zoomFrame = 0;
      const size = Math.round(fontTarget);
      if (size === term.options.fontSize) return;
      term.options.fontSize = size;
      scheduleFit();
    });
  };
  // One step of Ctrl+plus/minus or a mouse wheel notch: about 15 %, like a browser's zoom steps,
  // and always at least one pixel.
  const ZOOM_STEP = options.zoomStep;
  const zoomStep = (direction) => {
    const now = Math.round(fontTarget);
    zoom(direction > 0 ? Math.max(now + 1, Math.round(now * ZOOM_STEP)) : Math.min(now - 1, Math.round(now / ZOOM_STEP)));
  };
  // A mouse wheel notch (deltaY about 100, or line units) is one step; a touchpad pinch sends
  // many small deltas, which scale the size continuously (100 units of pinch: about 2.7x).
  const PINCH_UNITS = 100 / options.pinchSpeed;
  document.addEventListener(
    "wheel",
    (event) => {
      if (!event.ctrlKey) return;
      event.preventDefault();
      event.stopPropagation(); // xterm.js would scroll as well
      if (!event.deltaY) return;
      if (event.deltaMode !== 0 || Math.abs(event.deltaY) >= 50) zoomStep(-event.deltaY);
      else zoom(fontTarget * Math.exp(-event.deltaY / PINCH_UNITS));
    },
    { capture: true, passive: false },
  );

  // ------------------------------------------------------------ clipboard

  const copySelection = () => {
    const text = term.getSelection();
    if (!text) return false;
    navigator.clipboard.writeText(text).catch(() => showNotice("Copying to the clipboard was blocked."));
    term.clearSelection();
    return true;
  };
  const pasteClipboard = () => {
    navigator.clipboard
      .readText()
      .then((text) => text && term.paste(text))
      .catch(() => showNotice("Reading the clipboard was blocked; use Ctrl+V."));
  };

  // OSC 52: the program copies text. Reading the clipboard ("?") is refused, and the replay of
  // earlier output does not copy again.
  term.parser.registerOscHandler(52, (data) => {
    const content = data.slice(data.indexOf(";") + 1);
    if (history || !content || content === "?") return true;
    let text;
    try {
      text = new TextDecoder().decode(Uint8Array.from(atob(content), (character) => character.charCodeAt(0)));
    } catch {
      return true; // not Base64
    }
    navigator.clipboard
      .writeText(text)
      .catch(() => showNotice("The program could not copy text: the browser allows it only while this page is in front."));
    return true;
  });

  // ------------------------------------------------------------ progress (OSC 9;4)

  // The sequence ConEmu introduced: ESC ] 9 ; 4 ; state ; percent. Windows Terminal shows it, too.
  const progress = document.getElementById("progress");
  const PROGRESS_STATES = ["", "normal", "error", "indeterminate", "paused"];
  let progressValue = 0;
  const showProgress = (state, value) => {
    progress.hidden = state === 0;
    progress.className = PROGRESS_STATES[state];
    if (state === 1 || value > 0) progressValue = Math.min(value, 100); // error and paused may leave it out
    if (state === 0) progressValue = 0;
    progress.style.width = state === 3 ? "" : progressValue + "%";
    progressText = state === 0 || state === 3 ? "" : progressValue + "% ";
    applyTitle();
  };
  term.parser.registerOscHandler(9, (data) => {
    const match = /^4;([0-4])(?:;(\d*))?$/.exec(data);
    if (!match) return false;
    showProgress(Number(match[1]), Number(match[2] || 0));
    return true;
  });

  // ------------------------------------------------------------ search (Ctrl+F)

  const searchBar = document.getElementById("search");
  const searchInput = document.getElementById("search-input");
  const searchCount = document.getElementById("search-count");
  const searchCase = document.getElementById("search-case");
  const DECORATIONS = {
    matchBackground: "#c19c0088",
    matchOverviewRuler: "#c19c00",
    activeMatchBackground: "#f9a825",
    activeMatchColorOverviewRuler: "#f9a825",
  };
  const searchOptions = () => ({
    caseSensitive: searchCase.getAttribute("aria-pressed") === "true",
    decorations: DECORATIONS,
  });
  const find = (backwards) => {
    const text = searchInput.value;
    if (!text) {
      search.clearDecorations();
      searchCount.textContent = "";
      return;
    }
    const found = backwards ? search.findPrevious(text, searchOptions()) : search.findNext(text, searchOptions());
    if (!found) searchCount.textContent = "none";
  };
  search.onDidChangeResults(({ resultIndex, resultCount }) => {
    if (!searchInput.value) return;
    searchCount.textContent = resultCount ? `${resultIndex + 1} / ${resultCount}` : "none";
  });
  const openSearch = () => {
    closePanels();
    searchBar.hidden = false;
    const selected = term.getSelection();
    if (selected && !selected.includes("\n")) searchInput.value = selected;
    searchInput.select();
    searchInput.focus();
    if (searchInput.value) find(false);
  };
  const closeSearch = () => {
    searchBar.hidden = true;
    search.clearDecorations();
    term.clearSelection();
    term.focus();
  };
  // Typing searches from where the last match was, so the highlight follows the text as it grows.
  searchInput.addEventListener("input", () => {
    term.clearSelection();
    find(false);
  });
  searchInput.addEventListener("keydown", (event) => {
    if (event.key === "Enter" || event.key === "F3") {
      event.preventDefault();
      find(event.shiftKey);
    } else if (event.key === "Escape") {
      closeSearch();
    }
  });
  searchCase.addEventListener("click", () => {
    searchCase.setAttribute("aria-pressed", String(searchCase.getAttribute("aria-pressed") !== "true"));
    term.clearSelection();
    find(false);
    searchInput.focus();
  });
  document.getElementById("search-next").addEventListener("click", () => find(false));
  document.getElementById("search-previous").addEventListener("click", () => find(true));
  document.getElementById("search-close").addEventListener("click", closeSearch);
  document.getElementById("search-button").addEventListener("click", () => (searchBar.hidden ? openSearch() : closeSearch()));

  // ------------------------------------------------------------ save (Ctrl+S)

  // The whole output with its scrollback as plain text; lines the terminal wrapped become one again.
  const saveOutput = () => {
    const buffer = term.buffer.normal;
    const lines = [];
    for (let index = 0; index < buffer.length; index++) {
      const line = buffer.getLine(index);
      if (!line) continue;
      const text = line.translateToString(true);
      if (line.isWrapped && lines.length) lines[lines.length - 1] += text;
      else lines.push(text);
    }
    while (lines.length && !lines[lines.length - 1]) lines.pop();
    const stamp = new Date().toISOString().slice(0, 19).replace("T", " ").replace(/:/g, "-");
    const name = `${title.replace(/[\\/:*?"<>|\u25CF]+/g, " ").trim() || "output"} ${stamp}.txt`;
    const link = document.createElement("a");
    link.href = URL.createObjectURL(new Blob([lines.join("\r\n") + "\r\n"], { type: "text/plain;charset=utf-8" }));
    link.download = name;
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 10000);
  };
  document.getElementById("save-button").addEventListener("click", saveOutput);

  // ------------------------------------------------------------ info panel (paths, start and end)

  // Exit code 0 is success, as for every Windows program; anything else is shown as a failure.
  // Large codes are Windows status codes (e.g. 0xC000013A: ended by Ctrl+C or closing the console).
  const exitCodeText = (code) => (code > 0xffff ? `0x${(code >>> 0).toString(16).toUpperCase()}` : String(code));
  const endText = (code) =>
    code === 0 ? "The program has ended successfully (exit code 0)" : `The program has ended with exit code ${exitCodeText(code)}`;
  const timeText = (ms) => new Date(ms).toLocaleString();
  const durationText = (ms) => {
    const seconds = Math.round(ms / 1000);
    const parts = [Math.floor(seconds / 3600), Math.floor(seconds / 60) % 60, seconds % 60];
    return parts[0] ? `${parts[0]} h ${parts[1]} min` : parts[1] ? `${parts[1]} min ${parts[2]} s` : `${parts[2]} s`;
  };
  const run = { started: 0, ended: 0, code: null };
  const infoList = document.getElementById("info-list");
  const infoRows = () => {
    const rows = (config.info || []).map(([label, text]) => [label, text, ""]);
    rows.push(["Started", run.started ? timeText(run.started) : "not yet", ""]);
    if (run.ended) {
      const outcome = run.code === 0 ? "success" : "failure";
      const length = run.started ? `, after ${durationText(run.ended - run.started)}` : "";
      rows.push(["Ended", `${timeText(run.ended)}${length}`, ""]);
      rows.push(["Exit code", `${exitCodeText(run.code)} (${outcome})`, outcome]);
    } else if (run.started) {
      rows.push(["Ended", "still running", ""]);
    }
    return rows;
  };
  const showInfo = (update) => {
    Object.assign(run, update);
    infoList.replaceChildren();
    for (const [label, text, kind] of infoRows()) {
      const labelCell = document.createElement("dt");
      labelCell.textContent = label;
      const value = document.createElement("dd");
      value.textContent = text;
      if (kind) value.className = kind;
      infoList.append(labelCell, value);
    }
  };
  showInfo({});
  document.getElementById("info-copy").addEventListener("click", (event) => {
    const button = event.currentTarget;
    const text = infoRows()
      .map(([label, value]) => `${label}: ${value}`)
      .join("\r\n");
    navigator.clipboard.writeText(text).then(
      () => (button.textContent = "Copied"),
      () => (button.textContent = "Select and copy it"),
    );
  });

  // ------------------------------------------------------------ clear, and the open buttons

  // Like "Clear buffer" in Windows Terminal: the scrollback and the screen go, the line with the
  // cursor (often a prompt) stays. The program is not told; the host forgets the output too.
  const clearOutput = () => {
    term.clear();
    for (const entry of fresh.splice(0)) {
      entry.decoration.dispose();
      entry.marker.dispose();
    }
  };
  document.getElementById("clear-button").addEventListener("click", () => {
    clearOutput();
    send({ t: "clear" });
    term.focus();
  });
  // Shown only for what the program named (config "opens"); the host opens it.
  for (const button of document.querySelectorAll("#tools .open")) {
    const path = (config.opens || {})[button.dataset.what];
    if (!path) continue;
    button.hidden = false;
    button.title = `${button.dataset.label} (${path})`;
    button.setAttribute("aria-label", button.dataset.label);
    button.addEventListener("click", () => send({ t: "open", what: button.dataset.what }));
  }
  // The standalone package controls visibility independently of the app's shortcut settings.
  const toolbarButtons = { search: "search-button", save: "save-button", clear: "clear-button", wrap: "wrap-button",
    code: "open-code", settings: "open-settings", logs: "open-logs", crash_logs: "open-crash-logs",
    info: "info-button", view: "view-button", bookmark: "bookmark" };
  if (Array.isArray(config.buttons)) {
    for (const [name, id] of Object.entries(toolbarButtons)) {
      if (!config.buttons.includes(name)) document.getElementById(id).hidden = true;
    }
    // Left to right in the order of the list; the running-status indicator stays first.
    const tools = document.getElementById("tools");
    for (const name of config.buttons) {
      if (toolbarButtons[name]) tools.appendChild(document.getElementById(toolbarButtons[name]));
    }
  }

  // ------------------------------------------------------------ file paths

  // "C:\folder\file.py:9" (the launcher's reports) and 'File "C:\folder\file.py", line 9' (Python)
  // become links; a click opens the file in the editor at that line (host.py: open_in_editor).
  const PATH_PATTERNS = [
    /^(?:Crash log|Variable values): ((?:[A-Za-z]:\\|\\\\).+)$/g,
    /File "((?:[A-Za-z]:|\\\\)[^"]+)", line (\d+)/g,
    /((?:[A-Za-z]:|\\\\)\\[^\s"'<>|*?:]*[^\s"'<>|*?:.,;)\]]):(\d+)/g,
  ];
  term.registerLinkProvider({
    provideLinks(lineNumber, callback) {
      // A long path wraps onto the next rows: search the whole line the row belongs to.
      const buffer = term.buffer.active;
      let first = lineNumber - 1;
      if (!buffer.getLine(first)) return callback(undefined);
      while (first > 0 && buffer.getLine(first).isWrapped) first--;
      let last = first;
      while (buffer.getLine(last + 1) && buffer.getLine(last + 1).isWrapped) last++;
      let text = "";
      for (let row = first; row <= last; row++) text += buffer.getLine(row).translateToString(row === last);
      const at = (index) => ({ x: (index % term.cols) + 1, y: first + Math.floor(index / term.cols) + 1 });
      const links = [];
      const taken = [];
      for (const pattern of PATH_PATTERNS) {
        pattern.lastIndex = 0;
        for (const match of text.matchAll(pattern)) {
          const start = match.index;
          const end = start + match[0].length;
          if (taken.some(([from, to]) => start < to && end > from)) continue;
          taken.push([start, end]);
          const range = { start: at(start), end: at(end - 1) };
          if (range.start.y > lineNumber || range.end.y < lineNumber) continue; // on other rows
          const path = match[1];
          const number = Number(match[2] || 0);
          links.push({
            range,
            text: match[0],
            decorations: { underline: true, pointerCursor: true },
            activate: () => send({ t: "o", path, line: number }),
          });
        }
      }
      callback(links.length ? links : undefined);
    },
  });

  // ------------------------------------------------------------ keys

  term.attachCustomKeyEventHandler((event) => {
    if (event.type !== "keydown") return true;
    if (event.key === "F3") {
      event.preventDefault();
      if (searchBar.hidden) openSearch();
      else find(event.shiftKey);
      return false;
    }
    if (!event.ctrlKey || event.altKey || event.metaKey) return true;
    const key = event.key.toLowerCase();
    if (key === "c" && (event.shiftKey || term.hasSelection())) {
      copySelection();
      event.preventDefault();
      return false;
    }
    if (key === "v") return false; // the browser's own paste event reaches xterm.js
    if (key === "f") {
      event.preventDefault();
      openSearch();
      return false;
    }
    if (key === "s") {
      event.preventDefault();
      saveOutput();
      return false;
    }
    if (key === "=" || key === "+" || key === "-" || key === "0") {
      event.preventDefault();
      if (key === "0") zoom(DEFAULT_FONT_SIZE);
      else zoomStep(key === "-" ? -1 : 1);
      return false;
    }
    return true;
  });
  document.getElementById("terminal").addEventListener("contextmenu", (event) => {
    event.preventDefault();
    if (!copySelection()) pasteClipboard();
  });
  // Ctrl+F and Ctrl+S also while the focus is outside the terminal (e.g. in a panel).
  document.addEventListener("keydown", (event) => {
    if (!event.ctrlKey || event.altKey || event.target === searchInput) return;
    const key = event.key.toLowerCase();
    if (key === "f" && !term.textarea.contains(event.target)) {
      event.preventDefault();
      openSearch();
    } else if (key === "s" && !term.textarea.contains(event.target)) {
      event.preventDefault();
      saveOutput();
    }
  });

  // ------------------------------------------------------------ panels (options, info, bookmark)
  //
  // Pages cannot create bookmarks, so the star opens a short explanation. Ctrl+D inside the
  // terminal is "end of input" for the program; the panel takes the focus, so Ctrl+D pressed
  // while it is open reaches the browser instead.

  if (config.startLink) {
    document.getElementById("start-link-text").textContent = config.startLink;
    document.getElementById("start-link").hidden = false;
    document.getElementById("start-link-copy").addEventListener("click", (event) => {
      const button = event.currentTarget;
      navigator.clipboard.writeText(config.startLink).then(
        () => (button.textContent = "Copied"),
        () => (button.textContent = "Select and copy it"),
      );
    });
  }
  const panels = [
    [document.getElementById("info-button"), document.getElementById("info-panel")],
    [document.getElementById("view-button"), document.getElementById("view-panel")],
    [document.getElementById("bookmark"), document.getElementById("bookmark-panel")],
  ];
  const closePanels = () => {
    for (const [button, panel] of panels) {
      panel.hidden = true;
      button.setAttribute("aria-expanded", "false");
    }
  };
  document.getElementById("bookmark-ok").addEventListener("click", () => {
    closePanels();
    term.focus();
  });
  for (const [button, panel] of panels) {
    button.addEventListener("click", () => {
      const open = panel.hidden;
      closePanels();
      if (open) {
        searchBar.hidden = true;
        panel.hidden = false;
        button.setAttribute("aria-expanded", "true");
        panel.focus();
      } else {
        term.focus();
      }
    });
    panel.addEventListener("keydown", (event) => {
      if (event.key === "Escape") {
        closePanels();
        term.focus();
      }
    });
  }
  document.addEventListener("mousedown", (event) => {
    for (const [button, panel] of panels) {
      if (!panel.hidden && !panel.contains(event.target) && !button.contains(event.target)) {
        panel.hidden = true;
        button.setAttribute("aria-expanded", "false");
      }
    }
  });

  connect();
  term.focus();
})();
