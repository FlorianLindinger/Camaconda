# Browser terminal

A terminal emulator in the browser for Windows console programs. The program runs in a real
Windows pseudoconsole (ConPTY), so `input()`, Ctrl+C, colors, titles, cursor movement and
progress bars work as in the classic console.

This folder is self-contained: standard library only, Python 3.8+, Windows 10 1809 or newer,
and no imports from outside it. To use it in another project, copy the folder.

- [What the page adds](#what-the-page-adds)
- [Usage](#usage)
- [Settings and options](#settings-and-options)
- [Talking to the page from the program](#talking-to-the-page-from-the-program)
- [Tests](#tests)
- [Files](#files)

## What the page adds

**Reading the output**

- sharp text, zoom (Ctrl+wheel, touchpad pinch, Ctrl+/-/0; steps of about 15 %, a pinch scales
  smoothly, redrawn at most once per frame) and clickable links;
- search (Ctrl+F, F3) with all matches highlighted, and saving the output as text (Ctrl+S);
- file paths with a line number (`C:\app\main.py:9`, `File "...", line 9`) open in VS Code at
  that line, or in Notepad; never with the file's Windows association, which would run a `.py`;
- new output lights up briefly; following pauses while you scroll up and resumes at the bottom (⚙);
  touchpad scrolling is added up once per frame, so small movements are kept;
- clearing the output (🗑), which a reloaded page does not bring back.

**Copy, paste and selection** work like Windows Terminal: Ctrl+C copies a selection and otherwise
interrupts, Ctrl+V pastes, right-click copies or pastes. Programs can copy text, too (OSC 52, e.g.
`copy_to_clipboard` of Textual), but not read the clipboard. The selection stops at each line's text
and skips empty rows; copying keeps the text and line breaks. The pointer is an arrow, a hand over
links.

**Status and notifications**

- progress the program reports with `ESC ] 9 ; 4 ; state ; percent BEL` (as in Windows Terminal; state
  1 normal, 2 error, 3 without a value, 4 paused, 0 none): a thin bar at the top and the percentage in
  the tab title, e.g. `print("\x1b]9;4;1;42\a", end="", flush=True)`;
- notifications (⚙, Notifications) when the program ends, once on its next output, or on every
  output (at most once a second), while the tab is not in front; clicking one brings the browser
  window and the tab to the front. Optionally the browser also comes to the front when the
  program waits for input;
- optionally the program's CPU, memory and I/O use next to the status (⚙, off by default), added
  up over every process it started and measured every 2 seconds only while shown (`resources.py`);
- an info panel (ⓘ) with the command and working folder (or the `info` you give), the start and
  end time and the exit code, to copy as text;
- when the program ends: the exit code in the corner, green for 0 and red otherwise, and ✓ or ✗
  in the tab title.

**Buttons for the program's files** (optional): a code file (`</>`), a settings file (🔧), a log
folder and a crash-log folder, from the settings `code_file`, `settings_file`, `log_path` and
`crash_log_path`. A file opens in VS Code or Notepad, a folder in Explorer, brought to the front.
The page only says which button was pressed; the path comes from the settings, never from the page.

The program starts once the page has reported its size, so nothing it prints at start-up is
redrawn at another size.

## Usage

```bat
python browser_terminal                                   :: the command prompt in a new browser tab
python browser_terminal -- python -i                      :: any console program
python browser_terminal --title "My tool" -- python my_tool.py
python browser_terminal --config settings.json --cwd C:\work -- cmd /k dir
python browser_terminal --host-name my-tool.localhost --port 8765 --key my-secret-key -- python my_tool.py
```

The page opens in a new tab of the default browser, which is brought to the front.
`--config` names a JSON file with any of the settings listed in `complete_config()` in `host.py`
(theme, font, icon, ...). The exit code is the program's exit code.

From Python: `from browser_terminal import host; host.run({"title": "My tool"}, ["python", "my_tool.py"])`.

To start sooner, a program can bind the port and open the page before it imports the host:
`listener = opener.listen(port)` and `opener.open_browser(url)` (`opener.py` is cheap to import), then
`host.run(config, command, listener)` with the same `host_name` and `key`. With the setting
`ready_env_var`, the command also starts while the browser opens; it must write nothing until the file
named in that variable exists, because the console gets the page's size only then.

## Settings and options

**`settings.py`** holds the defaults of every terminal, each explained there: font and size,
cursor, colors, zoom limits and step, pinch speed, scroll speed and scrollback, how the gear
menu's switches start (light up and follow new output, front on input), the shortest time
between notifications, and whether opened files and folders come to the front. A program that
starts the terminal can still pass its own theme, font or scroll; those win. A value of the wrong
type falls back to the built-in default.

**Wrapping:** `WRAP_OUTPUT=True` in `settings.py` (or `wrap_output` in the caller's config)
sets the default for **Wrap lines to the window width** in the gear menu. The browser remembers
a user's override and applies it immediately, including on reconnect. Off uses horizontal
scrolling with a 1,000-column terminal; longer lines still wrap at that limit. Switching or
resizing changes the terminal dimensions seen by the running program, which may redraw its
output. The launcher passes `wrap_terminal_output` as the initial default. This changes the
terminal display, without inserting line breaks into the app's saved log.

By default, closing the tab ends the program (after 5 seconds, so a reload does not),
and the tab closes when the program ends. The page is served on 127.0.0.1 only, behind a secret
key in the address, and only that page may connect.

The config option `confirm_on_close` accepts `"close"` (default), `"prompt"`, and `"hide"`.
`"prompt"` requests the browser's leave-page confirmation while the command runs, including
reloads and navigation. Browsers control the wording and may suppress it without prior page
interaction. `"hide"` keeps the command running after the tab closes; reopen the same address
to reconnect. A browser tab cannot unconditionally block closing or control its window's
opacity, minimize/maximize buttons, or always-on-top state without affecting other tabs.

By default the address is new for every run. With `--host-name`, `--port` and `--key` (or the
same settings in `--config`) it stays the same, so it can be bookmarked while the program runs:
`http://my-tool.localhost:8765/my-secret-key/`. Names ending in `.localhost` reach this PC in Edge,
Chrome and Firefox. When the port is taken (e.g. by a second instance), the next free one is used.
A faint ☆ in the page's top-right corner explains how to bookmark it, and offers a start link
(setting `start_link`, e.g. `my-tool://start`) if your program registers one.

## Talking to the page from the program

A pseudoconsole cannot pass icons, colors or notifications on. Programs inside use `ui.py` instead:

```python
from browser_terminal import ui

if ui.inside():
    ui.request(icon=r"C:\icons\done.ico", colors=ui.colors_from_code("2F"))
    ui.request(notify="Export finished", failed=False)  # a notification, if switched on
    ui.request(waiting_for_input=True)  # before input(): may bring the browser to the front
    ui.request(info={"Current log file": r"C:\logs\run-123.log"})  # update a run-info field
```

The host application supplies its own labels and paths through the `info` config and can update
them with `ui.request(info={...})`. Existing labels are replaced and new labels appended; updates
are also sent when a page reconnects. Keep application-specific configuration paths and logging
decisions in the caller so this folder stays reusable on its own.

## Tests

`tests/` holds the package's own tests (standard library only, Windows): they run real
programs in a pseudoconsole and talk to the host like the page does, without a browser.

```bat
python -m unittest discover -s browser_terminal\tests
```

Frontend scrolling and output-following regressions can also be run with Node.js (no packages needed):

```bat
node --test browser_terminal/tests/test_web.cjs
```

## Files

| File | What it does |
| --- | --- |
| `host.py` | Starts everything: the server, the pseudoconsole session, the browser; `complete_config()` lists every config option |
| `opener.py` | Binds the port and opens the browser early; cheap to import |
| `web_server.py` | The local HTTP and WebSocket server, behind the secret key |
| `pseudoconsole.py` | The Windows pseudoconsole (ConPTY) and the program in it |
| `terminal_session.py` | One page connection: output, input, resizing, reconnects, the resource reports |
| `resources.py` | CPU, memory and I/O use of the program's whole process tree |
| `ui.py` | What programs inside use to talk to the page |
| `settings.py` | The defaults of every terminal |
| `__main__.py` | `python browser_terminal ...` |
| `web/index.html`, `web/terminal.js` | The page |
| `tests/` | The package's own tests |

These files are from the PyApp-Template launcher, MIT License (`LICENSE.txt`). Bundled from xterm.js:

| File | Origin |
| --- | --- |
| `web/xterm.js`, `web/xterm.css` | [xterm.js](https://github.com/xtermjs/xterm.js) 6.0.0 (`@xterm/xterm`), unchanged |
| `web/addon-fit.js` | `@xterm/addon-fit` 0.11.0, unchanged |
| `web/addon-web-links.js` | `@xterm/addon-web-links` 0.12.0, unchanged |
| `web/addon-search.js` | `@xterm/addon-search` 0.16.0, unchanged |

The xterm.js files are bundled so the terminal works offline and on locked-down PCs. They are
under the MIT License of the xterm.js authors (`web/LICENSE-xterm.js.txt`); keep that file when
you distribute them. To update them, replace them with the same files from newer npm packages
and try the page with a test program (colors, input, Ctrl+C, resizing, zoom,
scrolling, search, links).
