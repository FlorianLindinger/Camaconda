"""Watches the raw signal of every frame: warnings and the held peak."""

import logging
import threading
import time

from src import config
from src.core.state import AppSignals

log = logging.getLogger(__name__)


class PowerWatch:
    """Reports too much signal and holds the highest value."""

    def __init__(self, signals: AppSignals) -> None:
        self._signals = signals
        self._peak_lock = threading.Lock()  # the GUI resets the peak
        self.peak: float | None = None  # [%], of this camera session
        self._saturation_notified = False
        # start time, peak %, limit, below the limit since (None: still above)
        self._episode: tuple[float, float, float, float | None] | None = None

    def reset(self) -> None:
        self._saturation_notified = False
        self._episode = None
        self.reset_peak()

    def reset_peak(self) -> None:
        with self._peak_lock:
            self.peak = None

    def hold_peak(self, percent: float) -> None:
        # The held peak and the bar fill use the same unaveraged full-frame signal.
        with self._peak_lock:
            if self.peak is None or percent > self.peak:
                self.peak = percent

    def track(
        self,
        max_percent: float,
        limit: float,
        *,
        enabled: bool = True,
        messages: bool = True,
    ) -> None:
        """Report signal above the allowed maximum.

        ``enabled``: the camera's high signal banner and alert are on. ``messages``:
        its "Power above ... %" messages in the output (independent of ``enabled``).
        """
        if not enabled:
            self._saturation_notified = False
        elif max_percent >= 100 and not self._saturation_notified:
            self._saturation_notified = True
            self._signals.power_saturated.emit(max_percent)
        elif max_percent < 99:
            self._saturation_notified = False
        if not messages:
            self._episode = None  # a later episode starts with a message again
            return
        now = time.monotonic()
        episode = self._episode
        if episode is not None and episode[2] != limit:
            self._end_episode(now)  # the limit was changed: report the old one
            episode = None
        if max_percent > limit:
            if episode is None:
                self._episode = (now, max_percent, limit, None)
                log.warning(f"Power above {limit:g} %: {max_percent:.1f} %")
            else:
                start, peak, _limit, _below = episode
                self._episode = (start, max(peak, max_percent), limit, None)
        elif episode is not None:
            # short dips (like the banner's) don't end the episode
            start, peak, _limit, below_since = episode
            if below_since is None:
                below_since = now
                self._episode = (start, peak, limit, now)
            if now - below_since >= config.BANNER_HOLD_S:
                self._end_episode(below_since)

    def _end_episode(self, end: float) -> None:
        episode, self._episode = self._episode, None
        if episode is None:
            return
        start, peak, limit, below_since = episode
        end = below_since if below_since is not None else end
        log.warning(
            f"Power was above {limit:g} % for {end - start:.1f} s, "
            f"highest: {peak:.1f} %"
        )
