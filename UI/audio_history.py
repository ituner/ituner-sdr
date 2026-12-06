"""Bounded, timestamped PCM for the Home waterfall's local replay."""
from bisect import bisect_right
from collections import deque
from dataclasses import dataclass
from operator import attrgetter
import struct
import threading

from waterfall_history import HISTORY_SECONDS

MAX_AUDIO_BYTES = 64 * 1024 * 1024


class TunedPCM(bytes):
    """One complete speaker quantum with its acquisition tuning."""
    def __new__(cls, pcm, tuned_khz):
        packet = super().__new__(cls, pcm)
        packet.tuned_khz = tuned_khz
        return packet


@dataclass(frozen=True, slots=True)
class AudioBlock:
    start: float
    end: float
    pcm: bytes
    rate: int
    channels: int
    tuned_khz: float | None = None


class AudioHistory:
    def __init__(self, seconds=HISTORY_SECONDS, max_bytes=MAX_AUDIO_BYTES):
        self.seconds = seconds
        self.max_bytes = max_bytes
        self._lock = threading.Lock()
        self._blocks = deque()
        self._bytes = 0
        self._source = None
        self._owner = None
        self._cursor = None
        self._end = None
        self._last_write = None
        self._finished = False
        self._last_output = ()
        self._was_replaying = False

    def _stop(self):
        self._cursor = self._end = None
        self._finished = False

    def _select_source(self, source):
        if self._source != source:
            self._source = source
            self._blocks.clear()
            self._bytes = 0
            self._owner = self._last_write = None
            self._stop()

    def bind(self, owner, source):
        with self._lock:
            self._select_source(source)
            if self._owner is not owner:
                self._owner = owner
                self._last_write = None
                self._last_output = ()
                self._was_replaying = False
                self._stop()

    def unbind(self, owner):
        with self._lock:
            if self._owner is owner:
                self._owner = self._last_write = None
                self._stop()

    def _expire(self, now):
        while self._blocks and (self._blocks[0].end <= now - self.seconds or self._bytes > self.max_bytes):
            self._bytes -= len(self._blocks.popleft().pcm)

    def _can_play(self, timestamp, now):
        return (timestamp is not None and self._owner is not None and self._last_write is not None
                and now - self._last_write <= 1.0 and bool(self._blocks)
                and max(self._blocks[0].start, now - self.seconds) <= timestamp < self._blocks[-1].end)

    def can_play(self, timestamp, now):
        with self._lock:
            return self._can_play(timestamp, now)

    def frequency_at(self, timestamp):
        if timestamp is None:
            return None
        with self._lock:
            index = bisect_right(self._blocks, timestamp, key=attrgetter('start')) - 1
            if index >= 0:
                block = self._blocks[index]
                if timestamp < block.end:
                    return block.tuned_khz
        return None

    def start(self, timestamp, now):
        with self._lock:
            if not self._can_play(timestamp, now):
                return False
            self._cursor = timestamp
            self._end = self._blocks[-1].end
            self._finished = False
            return True

    def stop(self):
        with self._lock:
            self._stop()

    def tick(self, now):
        """Give the display a playback timestamp and a one-shot completion flag."""
        with self._lock:
            self._expire(now)
            if self._cursor is not None and not self._can_play(self._cursor, now):
                self._stop()
            finished = self._finished
            self._finished = False
            return self._cursor, finished

    def _read(self, start, frames, rate, channels):
        output = bytearray(frames * channels * 2)
        end = min(start + frames / rate, self._end)
        index = max(0, bisect_right(self._blocks, start, key=attrgetter('start')) - 1)
        for i in range(index, len(self._blocks)):
            block = self._blocks[i]
            if block.start >= end:
                break
            if block.end <= start:
                continue
            first = max(0, round((block.start - start) * rate))
            last = min(frames, round((min(block.end, end) - start) * rate))
            if first >= last:
                continue
            if (block.rate, block.channels) == (rate, channels):
                frame_bytes = channels * 2
                source = max(0, round((start - block.start) * rate) + first) * frame_bytes
                data = block.pcm[source:source + (last - first) * frame_bytes]
                offset = first * frame_bytes
                output[offset:offset + len(data)] = data
            else:
                self._convert_segment(output, block, start, first, last, rate, channels)
        return bytes(output)

    @staticmethod
    def _convert_segment(output, block, start, first, last, rate, channels):
        source_frames = len(block.pcm) // (2 * block.channels)
        for frame in range(first, last):
            source_frame = min(source_frames - 1, max(0, round((start - block.start + frame / rate) * block.rate)))
            offset = source_frame * block.channels * 2
            if channels == 1 and block.channels == 2:
                left, right = struct.unpack_from('<hh', block.pcm, offset)
                struct.pack_into('<h', output, frame * 2, (left + right) // 2)
            else:
                for channel in range(channels):
                    sample, = struct.unpack_from('<h', block.pcm, offset + min(channel, block.channels - 1) * 2)
                    struct.pack_into('<h', output, (frame * channels + channel) * 2, sample)

    def speaker_pcm(self, owner, live_pcm, rate, channels, now, *, muted=False, tuned_khz=None):
        """Record live output, then select a replay block for this same sink."""
        if not live_pcm or rate <= 0 or channels not in (1, 2) or len(live_pcm) % (2 * channels):
            return live_pcm
        frames = len(live_pcm) // (2 * channels)
        period = frames / rate
        with self._lock:
            if owner is not self._owner:
                return live_pcm
            start = now
            if self._blocks:
                previous_end = self._blocks[-1].end
                if now - previous_end <= min(.01, period / 2):
                    start = previous_end
            captured = bytes(len(live_pcm)) if muted else bytes(live_pcm)
            self._blocks.append(AudioBlock(start, start + period, captured, rate, channels, tuned_khz))
            self._bytes += len(captured)
            self._last_write = now
            self._expire(now)
            replaying = self._cursor is not None
            output = live_pcm
            if replaying:
                output = bytes(len(live_pcm)) if muted else self._read(self._cursor, frames, rate, channels)
                self._cursor += period
                if self._cursor >= self._end - 1e-9:
                    self._stop()
                    self._finished = True
            if replaying != self._was_replaying and not muted and len(self._last_output) == channels:
                output = bytearray(output)
                fade_frames = min(frames, max(1, rate // 200))
                for frame in range(fade_frames):
                    gain = (frame + 1) / fade_frames
                    for channel, previous in enumerate(self._last_output):
                        offset = (frame * channels + channel) * 2
                        sample, = struct.unpack_from('<h', output, offset)
                        struct.pack_into('<h', output, offset, round(previous * (1 - gain) + sample * gain))
                output = bytes(output)
            self._last_output = (0,) * channels if muted else struct.unpack_from('<' + 'h' * channels, output, len(output) - 2 * channels)
            self._was_replaying = replaying
            return output
