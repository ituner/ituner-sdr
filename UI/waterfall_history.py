"""Bounded, UI-thread-owned waterfall scrollback; no audio or disk work."""
from bisect import bisect_right
from collections import deque
from dataclasses import dataclass
from functools import lru_cache
from operator import itemgetter
import time


MAX_REVIEW_MAGNIFICATION = 64
HISTORY_SECONDS = 300
MAX_VIEW_FPS = 60


@lru_cache(maxsize=16)
def _palette(channels):
    return channels


@dataclass(frozen=True, slots=True)
class CompactRow:
    pixels: bytes
    palette: tuple
    captured_at: float

    @classmethod
    def capture(cls, pixels, mapper):
        return cls(bytes(pixels), _palette(tuple(bytes(c) for c in mapper)), time.monotonic())

    def rgba(self):
        # bytes.translate maps whole rows in C, avoiding per-pixel Python work.
        result = bytearray(len(self.pixels) * 4)
        for channel, lut in enumerate(self.palette):
            result[channel::4] = self.pixels.translate(lut)
        result[3::4] = b'\xff' * len(self.pixels)
        return result


class WaterfallPixels(bytes):
    """RGBA upload bytes carrying their already-computed intensity row."""
    def __new__(cls, rgba, compact):
        result = super().__new__(cls, rgba)
        result.compact = compact
        return result


@dataclass(frozen=True, slots=True)
class HistoryRow:
    compact: CompactRow
    center_khz: float
    span_khz: float
    presented_at: float


@dataclass(frozen=True, slots=True)
class ReceiverSettings:
    mode: str
    passband: tuple[float, float] | None


class WaterfallHistory:
    """Five minutes, at most 30 distinct rows/sec, one byte per column.

    Absolute row IDs keep a reviewed window stationary as live rows arrive.
    A ring provides O(1) insertion and viewport lookup; duplicate presentation
    rows and bursts within one sampling bucket do not inflate RAM use.
    """
    def __init__(self, width, seconds=HISTORY_SECONDS, max_fps=30):
        self.width = width
        self.seconds = seconds
        self.max_fps = max_fps
        self.capacity = int(seconds * max_fps) + 1
        self.clear()

    def clear(self):
        self.rows = [None] * self.capacity
        self.views = deque(maxlen=int(self.seconds * MAX_VIEW_FPS) + 2)
        self.settings = deque(maxlen=self.views.maxlen)
        self.first = self.next = 0
        self.last_bucket = None
        self.live()

    @property
    def reviewing(self):
        return self.anchor is not None

    def live(self):
        self.anchor = None
        self._review_at = None
        self.review_magnification = 1.0

    def begin_review(self):
        """Freeze the latest captured row until the operator returns to live."""
        if not self.reviewing and self.first < self.next:
            self.anchor = self.next - 1
            if self.views:
                self._review_at = self.views[-1][0]
        return self.reviewing

    @property
    def review_timestamp(self):
        if self.reviewing and (row_time := self.timestamp()) is not None:
            return row_time if self._review_at is None else max(row_time, self._review_at)
        return None

    @property
    def review_view(self):
        if (when := self.review_timestamp) is not None:
            view_index = bisect_right(self.views, when, key=itemgetter(0)) - 1
            if view_index >= 0:
                _, center_khz, span_khz = self.views[view_index]
                return center_khz, span_khz / self.review_magnification
            row = self.rows[self.top() % self.capacity]
            if row.center_khz is not None and row.span_khz is not None and row.span_khz > 0:
                return row.center_khz, row.span_khz / self.review_magnification
        return None

    @property
    def review_settings(self):
        if (when := self.review_timestamp) is not None:
            index = bisect_right(self.settings, when, key=itemgetter(0)) - 1
            if index >= 0:
                return self.settings[index][1]
        return None

    def record_view(self, now, center_khz, span_khz):
        """Remember the displayed RF window independently of receiver rows."""
        if span_khz > 0 and (not self.views or self.views[-1][1:] != (center_khz, span_khz)):
            self.views.append((now, center_khz, span_khz))

    def record_settings(self, now, settings):
        """Keep one entry per mode or passband change on the replay clock."""
        if not self.settings or self.settings[-1][1] != settings:
            self.settings.append((now, settings))

    def zoom_review(self, factor):
        """Magnify stored RF rows independently of the receiver's live span."""
        view = self.review_view
        if view is None or factor <= 0:
            return None
        previous = self.review_magnification
        self.review_magnification = min(MAX_REVIEW_MAGNIFICATION, max(1.0, previous * factor))
        return view[1] * previous / self.review_magnification

    def expire(self, now):
        cutoff = now - self.seconds
        # Carry the last unchanged values across the start of the rolling window.
        for timeline in (self.views, self.settings):
            while len(timeline) > 1 and timeline[1][0] <= cutoff:
                timeline.popleft()
        while self.first < self.next:
            if self.rows[self.first % self.capacity].presented_at >= cutoff:
                break
            self.rows[self.first % self.capacity] = None
            self.first += 1
        if self.first == self.next:
            self.live()

    def append(self, compact, center_khz, span_khz, now):
        self.expire(now)
        if compact is None or len(compact.pixels) != self.width:
            return False
        bucket = int(compact.captured_at * self.max_fps)
        if (self.last_bucket is not None and bucket <= self.last_bucket
                or compact.captured_at < now - self.seconds):
            return False
        self.last_bucket = bucket
        self.rows[self.next % self.capacity] = HistoryRow(compact, center_khz, span_khz, now)
        self.next += 1
        self.first = max(self.first, self.next - self.capacity)
        return True

    def top(self):
        if self.first == self.next:
            return None
        newest = self.next - 1
        if self.anchor is not None:
            self.anchor = min(newest, max(self.first, self.anchor))
        return newest if self.anchor is None else self.anchor

    def scroll(self, older_rows):
        if self.begin_review():
            self.anchor = min(self.next - 1, max(self.first, self.top() - int(older_rows)))
            self._review_at = None

    def window(self, height):
        top = self.top()
        if top is None:
            return ()
        return tuple(self.rows[i % self.capacity]
                     for i in range(top, max(self.first - 1, top - int(height)), -1))

    def timestamp(self):
        top = self.top()
        return None if top is None else self.rows[top % self.capacity].presented_at

    def available_age(self, now):
        if self.next - self.first < 2:
            return 0.0
        return min(self.seconds, max(0.0, now - self.rows[self.first % self.capacity].presented_at))

    def seek(self, timestamp):
        """Select the last row at or before a time and return the clamped time."""
        if self.first == self.next:
            return None
        oldest = self.rows[self.first % self.capacity].presented_at
        newest = self.rows[(self.next - 1) % self.capacity].presented_at
        self._review_at = max(oldest, timestamp)
        timestamp = min(newest, self._review_at)
        low, high = self.first, self.next
        while low < high:
            mid = (low + high) // 2
            if self.rows[mid % self.capacity].presented_at <= timestamp:
                low = mid + 1
            else:
                high = mid
        self.anchor = max(self.first, low - 1)
        return timestamp

    def age(self, now):
        timestamp = self.timestamp()
        return 0 if timestamp is None else max(0, now - timestamp)
