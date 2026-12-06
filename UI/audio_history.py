"""Bounded, timestamped PCM for the Home waterfall's local replay."""
from bisect import bisect_right
from collections import deque
from dataclasses import dataclass
import math
from operator import attrgetter
import struct
import threading

from waterfall_history import HISTORY_SECONDS

MAX_AUDIO_BYTES = 64 * 1024 * 1024
MAX_SCRUB_SPEED = 4.0
SCRUB_SPEED_SCALE = 8.0
SCRUB_SETTLE_SECONDS = .045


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


@dataclass(slots=True)
class Scrub:
    target: float
    updated_at: float
    position: float
    speed: float = 0.0
    jumped: bool = False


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
        self._output_interval = None
        self._last_write = None
        self._finished = False
        self._scrub = None
        self._last_output = ()
        self._output_mode = "live"

    def _stop(self):
        self._cursor = self._end = None
        self._output_interval = None
        self._finished = False
        self._scrub = None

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
                self._output_mode = "live"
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

    def _play_at(self, timestamp, now):
        self._cursor = self._end = None
        self._output_interval = None
        self._finished = False
        if not self._can_play(timestamp, now):
            return False
        self._cursor = timestamp
        self._end = self._blocks[-1].end
        return True

    def start(self, timestamp, now):
        with self._lock:
            self._scrub = None
            return self._play_at(timestamp, now)

    def begin_scrub(self, timestamp, now, *, keep_playing=False):
        with self._lock:
            self._scrub = Scrub(timestamp, now, timestamp)
            if not keep_playing or (self._cursor is None and self._output_interval is None):
                self._play_at(timestamp, now)

    def scrub_to(self, timestamp, now):
        """Replace the current audition target without queuing seeks."""
        with self._lock:
            scrub = self._scrub
            if scrub is None:
                self._scrub = Scrub(timestamp, now, timestamp)
                self._play_at(timestamp, now)
                return
            distance = timestamp - scrub.target
            if not distance:
                return
            # A few pixels can span seconds on the full five-minute scale.
            # Use a slower audible rate while keeping the cue at the finger.
            speed = abs(distance) / (SCRUB_SPEED_SCALE * max(.016, now - scrub.updated_at))
            speed = math.copysign(min(MAX_SCRUB_SPEED, max(.25, speed)), distance)
            scrub.jumped |= abs(timestamp - scrub.position) > .003 or speed * scrub.speed <= 0
            scrub.target, scrub.updated_at, scrub.position, scrub.speed = timestamp, now, timestamp, speed
            self._cursor = self._end = None
            self._output_interval = None
            self._finished = False

    def end_scrub(self, now):
        with self._lock:
            scrub, self._scrub = self._scrub, None
            if scrub is not None and scrub.speed:
                self._play_at(scrub.target, now)
            return self._cursor is not None or self._output_interval is not None

    def stop(self):
        with self._lock:
            self._stop()

    def tick(self, now):
        """Follow the clock of the audio quantum currently being played."""
        with self._lock:
            self._expire(now)
            if self._output_interval is not None:
                start, end, submitted_at = self._output_interval
                position = start + max(0.0, now - submitted_at)
                if position < end - 1e-9:
                    return position, False
                self._output_interval = None
            if self._cursor is not None and not self._can_play(self._cursor, now):
                self._cursor = self._end = None
            finished = self._finished
            self._finished = False
            return self._cursor, finished

    def _read(self, start, frames, rate, channels, limit):
        output = bytearray(frames * channels * 2)
        end = min(start + frames / rate, limit)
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

    def _read_scrub(self, position, speed, frames, rate, channels):
        # Read one forward PCM window, then interpolate it at a signed rate.
        # The window is bounded by the output quantum and maximum scrub speed.
        travel = (frames - 1) * speed
        start = position + min(0, travel) / rate
        size = math.ceil(abs(travel)) + 2
        data = self._read(start, size, rate, channels, self._blocks[-1].end)
        source = struct.unpack(f"<{size * channels}h", data)
        output = bytearray(frames * channels * 2)
        offset = max(0, -travel)
        for frame in range(frames):
            index = max(0, offset + frame * speed)
            left = int(index)
            fraction = index - left
            for channel in range(channels):
                sample = source[left * channels + channel]
                following = source[(left + 1) * channels + channel]
                struct.pack_into("<h", output, (frame * channels + channel) * 2,
                                 round(sample + (following - sample) * fraction))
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
            scrub = self._scrub
            if scrub is not None and scrub.speed and now - scrub.updated_at >= max(period, SCRUB_SETTLE_SECONDS):
                scrub.speed = 0.0
                self._play_at(scrub.target, now)
            mode = "live"
            jumped = False
            output = live_pcm
            if scrub is not None and scrub.speed:
                mode = "scrub"
                jumped = scrub.jumped
                scrub.jumped = False
                output = (bytes(len(live_pcm)) if muted else
                          self._read_scrub(scrub.position, scrub.speed, frames, rate, channels))
                scrub.position += period * scrub.speed
            elif self._cursor is not None:
                mode = "replay"
                output = (bytes(len(live_pcm)) if muted else
                          self._read(self._cursor, frames, rate, channels, self._end))
                self._output_interval = self._cursor, min(self._cursor + period, self._end), now
                self._cursor += period
                if self._cursor >= self._end - 1e-9:
                    self._cursor = self._end = None
                    self._finished = True
            if (mode != self._output_mode or jumped) and not muted and len(self._last_output) == channels:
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
            self._output_mode = mode
            return output
