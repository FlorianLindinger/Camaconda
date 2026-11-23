"""Generic start-up splash screen that only needs tkinter (Python standard library).

A dark rounded card with a turning neon glow, an icon, a gradient title, a subtitle, cycling
messages and a status line. Nothing is app specific: everything comes in as arguments.

Two ways to use it:

* In a separate process (recommended): keeps animating while the app imports heavy
  libraries, and Tk never meets the app's own GUI toolkit::

      from gui.splash_tk import start_splash_process
      splash = start_splash_process("My App", subtitle="loading", icon="icon.png")
      ...  # slow start-up work
      splash.close()

* In the same process: call ``update()`` (or ``step()``) between slow steps; the animation
  only moves when you do (messages change after a time that depends on their length)::

      splash = TkSplash("My App", icon="icon.png")
      splash.step("Loading data")
      ...
      splash.close()

Preview: ``python splash_tk.py "My App" --icon icon.png --seconds 5``
"""

import argparse
import colorsys
import math
import os
import random
import subprocess
import sys
import threading
import time
import tkinter as tk
from pathlib import Path
from tkinter import font as tkfont

DEFAULT_MESSAGES = (
    "Warming up ...",
    "Polishing the pixels ...",
    "Counting photons ...",
    "Aligning the bits ...",
    "Almost there ...",
)
DEFAULT_GLOW_COLORS = ("#ff8fd8", "#a17dff", "#4f8dff", "#4fe3e0", "#a17dff", "#ff8fd8")
DEFAULT_TITLE_COLORS = ("#ff8fd8", "#a17dff", "#4fe3e0")

_CARD_W, _CARD_H, _RADIUS, _MARGIN = 560, 300, 26, 44
_CARD_COLOR = "#050608"
_BASE_COLOR = "#000001"  # the glow fades into this; transparent on Windows
# (distance outside the card edge, line width, brightness) from the outside in
_GLOW_RINGS = (
    (24, 10, 0.08),
    (18, 9, 0.14),
    (13, 8, 0.22),
    (8.5, 6, 0.35),
    (4.5, 4, 0.6),
)
_MESSAGE_COLOR = "#c8beff"
_FADE_S = 0.25
_CHUNKS_PER_RING = 32  # one color per chunk; each chunk is a smooth polyline
_POINTS_PER_CHUNK = 8


class TkSplash:
    """The splash window. All methods must be called from the thread that created it."""

    def __init__(
        self,
        title,
        subtitle="",
        icon=None,
        messages=DEFAULT_MESSAGES,
        glow_colors=DEFAULT_GLOW_COLORS,
        title_colors=DEFAULT_TITLE_COLORS,
        seconds_per_character=0.05,
        min_message_seconds=1.3,
        max_message_seconds=6.0,
    ):
        """``icon``: a PNG/GIF path. Each message stays ``seconds_per_character`` per
        character (between the min/max), fading in and out."""
        self.root = tk.Tk()
        self.root.withdraw()
        self.root.title(title)
        self.root.overrideredirect(True)
        self.root.attributes("-topmost", True)
        self.root.configure(bg=_BASE_COLOR)
        if os.name == "nt":
            self.root.attributes("-transparentcolor", _BASE_COLOR)
        self._scale = max(1.0, self.root.winfo_fpixels("1i") / 96)
        width = round((_CARD_W + 2 * _MARGIN) * self._scale)
        height = round((_CARD_H + 2 * _MARGIN) * self._scale)
        x = (self.root.winfo_screenwidth() - width) // 2
        y = (self.root.winfo_screenheight() - height) // 2
        self.root.geometry(f"{width}x{height}+{x}+{y}")
        self.canvas = tk.Canvas(
            self.root, width=width, height=height, bg=_BASE_COLOR, highlightthickness=0
        )
        self.canvas.pack()

        self._glow_colors = [_hex_to_rgb(c) for c in glow_colors]
        self._messages = list(messages) or [""]
        random.shuffle(self._messages)
        self._message_index = 0
        self._timing = (seconds_per_character, min_message_seconds, max_message_seconds)
        self._start = time.monotonic()
        self._last_message_switch = self._start
        self._phase = random.random()
        self._rings = self._draw_glow()
        self._draw_card()
        self._icon_image = self._draw_icon(icon)
        self._draw_title(title, [_hex_to_rgb(c) for c in title_colors])
        self._text(272, 152, subtitle, 12, "#dce1f0")
        self._message_item = self._text(272, 196, self._messages[0], 10, _MESSAGE_COLOR)
        self.canvas.itemconfigure(self._message_item, width=round(270 * self._scale))
        self._status_item = self._text(_CARD_W - 18, _CARD_H - 26, "", 9, "#8c91a5")
        self.canvas.itemconfigure(self._status_item, anchor="e")
        self.root.deiconify()
        self.update()

    # --- public ---

    def step(self, status: str) -> None:
        """Show what is happening now, switch to the next message and redraw."""
        self.canvas.itemconfigure(self._status_item, text=status)
        self._next_message()
        self.update()

    def update(self) -> None:
        """Advance the animation and let Tk draw (call this often while loading)."""
        now = time.monotonic()
        self._recolor_glow(now)
        self._animate_message(now)
        self.root.update()

    def run_until(self, done: threading.Event, minimum_seconds=0.0) -> None:
        """Animate until ``done`` is set (and ``minimum_seconds`` passed), then close."""

        def tick():
            if done.is_set() and time.monotonic() - self._start >= minimum_seconds:
                self.close()
                return
            now = time.monotonic()
            self._recolor_glow(now)
            self._animate_message(now)
            self.root.after(40, tick)

        tick()
        self.root.mainloop()

    def close(self) -> None:
        try:
            self.root.destroy()
        except tk.TclError:
            pass  # already closed

    # --- drawing ---

    def _xy(self, x, y):
        return (_MARGIN + x) * self._scale, (_MARGIN + y) * self._scale

    def _text(self, x, y, text, size, color, weight="normal"):
        return self.canvas.create_text(
            *self._xy(x, y),
            text=text,
            anchor="w",
            fill=color,
            font=("Segoe UI", -round(size * self._scale * 1.33), weight),
        )

    def _draw_glow(self):
        rings = []
        for distance, line_width, brightness in _GLOW_RINGS:
            rings.append((self._ring_items(distance, line_width), brightness))
        self._recolor_glow(time.monotonic(), rings)
        return rings

    def _ring_items(self, distance, line_width):
        """A ring around the card as chunks of smooth polylines (one color each)."""
        points = _rounded_rect_outline(distance, _CHUNKS_PER_RING * _POINTS_PER_CHUNK)
        points.append(points[0])
        items = []
        for chunk in range(_CHUNKS_PER_RING):
            part = points[
                chunk * _POINTS_PER_CHUNK : (chunk + 1) * _POINTS_PER_CHUNK + 1
            ]
            flat = [v for x, y in part for v in self._xy(x, y)]
            items.append(
                self.canvas.create_line(
                    flat,
                    width=line_width * self._scale,
                    capstyle="round",
                    joinstyle="round",
                    smooth=True,
                )
            )
        return items

    def _recolor_glow(self, now, rings=None):
        rings = rings if rings is not None else self._rings
        offset = self._phase + (now - self._start) * 0.12  # turns once in ~8 s
        base = _hex_to_rgb(_BASE_COLOR)
        for items, brightness in rings:
            count = len(items)
            for i, item in enumerate(items):
                color = _gradient(self._glow_colors, (i / count + offset) % 1.0)
                mixed = tuple(b + (c - b) * brightness for b, c in zip(base, color))
                self.canvas.itemconfigure(item, fill=_rgb_to_hex(mixed))

    def _draw_card(self):
        points = _rounded_rect_outline(0, 120)
        flat = [v for x, y in points for v in self._xy(x, y)]
        self.canvas.create_polygon(flat, fill=_CARD_COLOR, outline="")
        # bright edge line on top of the card border
        self._edge = self._ring_items(0, 2)
        self._rings.append((self._edge, 0.95))

    def _draw_icon(self, icon):
        if not icon or not Path(icon).exists():
            return None
        try:
            image = tk.PhotoImage(file=str(icon))
        except tk.TclError:
            return None  # e.g. a format Tk can't read; PNG and GIF work
        target = 180 * self._scale
        divisor = max(1, math.ceil(max(image.width(), image.height()) / target))
        image = image.subsample(divisor)
        self.canvas.create_image(*self._xy(140, _CARD_H / 2), image=image)
        return image  # keep a reference, or Tk drops the image

    def _draw_title(self, title, colors):
        """One color per letter, blended from ``colors``: a gradient without images."""
        size = -round(34 * self._scale * 1.33)
        title_font = tkfont.Font(family="Segoe UI", size=size, weight="bold")
        while title and title_font.measure(title) > 270 * self._scale:
            title = title[:-2] + "…" if len(title) > 2 else ""
        total = max(1, title_font.measure(title))
        x0, y = self._xy(268, 112)
        x = x0
        for letter in title:
            color = _gradient(colors, min(1.0, (x - x0) / total))
            self.canvas.create_text(
                x, y, text=letter, anchor="w", font=title_font, fill=_rgb_to_hex(color)
            )
            x += title_font.measure(letter)

    def _message_seconds(self, text) -> float:
        per_character, shortest, longest = self._timing
        return min(longest, max(shortest, per_character * len(text)))

    def _animate_message(self, now):
        """Fade the message in and out (Tk has no transparency: blend the text color
        towards the card color), then switch to the next one."""
        text = self._messages[self._message_index]
        duration = self._message_seconds(text)
        age = now - self._last_message_switch
        if age >= duration:
            self._next_message()
            age = 0.0
        fade = min(1.0, age / _FADE_S, (duration - age) / _FADE_S)
        card, color = _hex_to_rgb(_CARD_COLOR), _hex_to_rgb(_MESSAGE_COLOR)
        mixed = tuple(c + (m - c) * max(0.0, fade) for c, m in zip(card, color))
        self.canvas.itemconfigure(self._message_item, fill=_rgb_to_hex(mixed))

    def _next_message(self):
        self._message_index = (self._message_index + 1) % len(self._messages)
        self.canvas.itemconfigure(
            self._message_item, text=self._messages[self._message_index]
        )
        self._last_message_switch = time.monotonic()


class SplashProcess:
    """Handle of a splash running in its own process; ``close()`` ends it."""

    def __init__(self, process: subprocess.Popen):
        self._process = process

    def close(self) -> None:
        if self._process.stdin is not None and not self._process.stdin.closed:
            self._process.stdin.close()  # EOF tells the splash to close


def start_splash_process(
    title, subtitle="", icon=None, messages=None, minimum_seconds=0.5
) -> SplashProcess | None:
    """Show the splash from a separate Python process. Returns ``None`` if that fails
    (a splash must never stop the app from starting)."""
    command = [
        sys.executable,
        str(Path(__file__).resolve()),
        title,
        "--subtitle",
        subtitle,
    ]
    command += ["--minimum-seconds", str(minimum_seconds), "--wait-for-stdin"]
    if icon:
        command += ["--icon", str(icon)]
    for message in messages or ():
        command += ["--message", message]
    try:
        process = subprocess.Popen(  # fixed script, separate arguments
            command,
            stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
        )
    except OSError:
        return None
    return SplashProcess(process)


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(description="Show the tkinter splash screen.")
    parser.add_argument("title")
    parser.add_argument("--subtitle", default="")
    parser.add_argument("--icon")
    parser.add_argument("--message", action="append", help="repeat for several")
    parser.add_argument("--seconds", type=float, default=4.0, help="preview length")
    parser.add_argument("--minimum-seconds", type=float, default=0.0)
    parser.add_argument(
        "--wait-for-stdin",
        action="store_true",
        help="close when stdin closes (app ready)",
    )
    args = parser.parse_args(argv)
    if os.name == "nt":
        try:
            import ctypes

            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except (AttributeError, OSError):
            pass
    splash = TkSplash(
        args.title,
        subtitle=args.subtitle,
        icon=args.icon,
        messages=args.message or DEFAULT_MESSAGES,
    )
    done = threading.Event()
    if args.wait_for_stdin:

        def wait():
            try:
                sys.stdin.buffer.read()
            finally:
                done.set()

        threading.Thread(target=wait, daemon=True).start()
    else:
        splash.root.after(int(args.seconds * 1000), done.set)
        splash.root.bind("<Escape>", lambda _event: done.set())
        splash.root.bind("<Button-1>", lambda _event: done.set())
    splash.run_until(done, args.minimum_seconds)


# --- Private helpers ---


def _rounded_rect_outline(distance, segments):
    """Points around the card's rounded rectangle, ``distance`` outside its edge."""
    radius = _RADIUS + distance
    left, top = -distance, -distance
    right, bottom = _CARD_W + distance, _CARD_H + distance
    straight_w, straight_h = right - left - 2 * radius, bottom - top - 2 * radius
    perimeter = 2 * (straight_w + straight_h) + 2 * math.pi * radius
    corners = (  # (corner center, start angle) clockwise from the top-left corner
        ((left + radius, top + radius), math.pi),
        ((right - radius, top + radius), 1.5 * math.pi),
        ((right - radius, bottom - radius), 0.0),
        ((left + radius, bottom - radius), 0.5 * math.pi),
    )
    edges = (straight_w, straight_h, straight_w, straight_h)
    points = []
    for k in range(segments):
        s = k / segments * perimeter
        for ((cx, cy), start), edge in zip(corners, edges):
            arc = 0.5 * math.pi * radius
            if s <= arc:
                angle = start + s / radius
                points.append(
                    (cx + radius * math.cos(angle), cy + radius * math.sin(angle))
                )
                break
            s -= arc
            if s <= edge:  # straight edge after this corner
                angle = start + 0.5 * math.pi
                ex, ey = cx + radius * math.cos(angle), cy + radius * math.sin(angle)
                dx, dy = -math.sin(angle), math.cos(angle)
                points.append((ex + dx * s, ey + dy * s))
                break
            s -= edge
    return points


def _gradient(colors, fraction):
    """Color at ``fraction`` (0..1) of evenly spaced color stops, blended in HLS space."""
    position = fraction * (len(colors) - 1)
    i = min(int(position), len(colors) - 2)
    t = position - i
    a = colorsys.rgb_to_hls(*(v / 255 for v in colors[i]))
    b = colorsys.rgb_to_hls(*(v / 255 for v in colors[i + 1]))
    hue_delta = (b[0] - a[0] + 0.5) % 1.0 - 0.5  # the short way around the color wheel
    hls = (
        (a[0] + t * hue_delta) % 1.0,
        a[1] + t * (b[1] - a[1]),
        a[2] + t * (b[2] - a[2]),
    )
    return tuple(round(v * 255) for v in colorsys.hls_to_rgb(*hls))


def _hex_to_rgb(color):
    color = color.lstrip("#")
    return tuple(int(color[i : i + 2], 16) for i in (0, 2, 4))


def _rgb_to_hex(rgb):
    return "#{:02x}{:02x}{:02x}".format(*(max(0, min(255, round(v))) for v in rgb))


if __name__ == "__main__":
    main()
