"""Explicit, capture-only CM5 microphone checks with asynchronous ALSA controls.

Only the named ES8316 card is used. Opening a settings page never opens capture;
PCM stays in memory and is neither recorded, monitored through speakers, nor
sent to a transmitter. All subprocess I/O belongs to one background worker.
"""
from array import array
from dataclasses import dataclass, replace
import json
import math
import os
from pathlib import Path
import queue
import re
import selectors
import subprocess
import sys
import threading
import time

GAIN_DB = (-3.5, 0.0, 2.5, 4.5, 7.0, 10.0, 13.0, 16.0, 18.0, 21.0, 24.0)
CARD = "CM5ES8316"
RATE = 48000
CHANNELS = 2
METER_FLOOR = -90.0
STARTUP_FRAMES = RATE // 4
STALE_SECONDS = 2.0


@dataclass(frozen=True)
class MicSnapshot:
    available: bool = False
    status: str = "idle"
    message: str = "Check microphone availability"
    testing: bool = False
    gain_index: int = 1
    gain_db: float = 0.0
    boost: bool = False
    peak_dbfs: float = METER_FLOOR
    rms_dbfs: float = METER_FLOOR
    clipping: bool = False
    has_signal: bool = False
    settings_busy: bool = False


def pcm_levels(data):
    """Measure complete S16_LE samples, including both capture channels."""
    values = array("h")
    values.frombytes(data[:len(data) // 2 * 2])
    if sys.byteorder != "little":
        values.byteswap()
    if not values:
        return METER_FLOOR, METER_FLOOR, False
    peak = max(abs(v) for v in values)
    rms = math.sqrt(sum(v * v for v in values) / len(values))
    def db(value):
        return max(METER_FLOOR, 20 * math.log10(value / 32768)) if value else METER_FLOOR
    return db(peak), db(rms), peak >= 32760


def _mixer_value(output):
    match = re.search(r"^\s*: values=(\w+)", output, re.MULTILINE)
    if match is None:
        raise ValueError("Microphone mixer returned no value")
    return match.group(1)


class MicrophoneController:
    def __init__(self, *, preferences_path=None, run=None, popen=None, clock=None):
        config = Path(os.environ.get("XDG_CONFIG_HOME", str(Path.home() / ".config")))
        self.preferences_path = Path(preferences_path) if preferences_path else config / "ituner-sdr" / "microphone.json"
        self._run = run or subprocess.run
        self._popen = popen or subprocess.Popen
        self._clock = clock or time.monotonic
        self._lock = threading.Lock()
        self._state = MicSnapshot()
        self._saved = False
        self._load_preferences()
        self._commands = queue.Queue()
        self._closed = threading.Event()
        self._wanted = threading.Event()
        self._process = None
        self._selector = None
        self._stderr = bytearray()
        self._partial = bytearray()
        self._skip_bytes = 0
        self._last_pcm = 0.0
        self._clip_until = 0.0
        self._thread = threading.Thread(target=self._worker, name="microphone-check", daemon=True)
        self._thread.start()

    def _load_preferences(self):
        try:
            data = json.loads(self.preferences_path.read_text())
            index, boost = data["gain_index"], data["boost"]
            if type(index) is not int or not 0 <= index < len(GAIN_DB) or type(boost) is not bool:
                return
            self._state = replace(self._state, gain_index=index, gain_db=GAIN_DB[index], boost=boost)
            self._saved = True
        except (OSError, ValueError, TypeError, KeyError):
            pass

    def _update(self, **values):
        with self._lock:
            self._state = replace(self._state, **values)

    def snapshot(self):
        with self._lock:
            return self._state

    def _queue(self, command, value=None):
        if not self._closed.is_set():
            self._commands.put((command, value))

    def refresh(self):
        if self._closed.is_set():
            return
        if not self.snapshot().testing:
            self._update(status="checking", message="Checking microphone input", settings_busy=True)
        self._queue("refresh")

    def start_test(self):
        if self._closed.is_set():
            return
        self._wanted.set()
        self._queue("start")

    start = start_test

    def stop_test(self):
        self._wanted.clear()
        self._queue("stop")

    stop = stop_test

    def set_gain(self, index):
        if type(index) is not int or not 0 <= index < len(GAIN_DB):
            raise ValueError("Invalid microphone gain step")
        self._queue("gain", index)

    def set_boost(self, enabled):
        if type(enabled) is not bool:
            raise ValueError("Microphone boost must be a boolean")
        self._queue("boost", enabled)

    def close(self, *, wait=False):
        """Release capture asynchronously; wait is only for process shutdown/tests."""
        self._wanted.clear()
        self._closed.set()
        if wait and threading.current_thread() is not self._thread:
            self._thread.join(timeout=3)

    def _command(self, args):
        result = self._run(args, capture_output=True, text=True, timeout=1.5, check=False)
        if result.returncode:
            raise RuntimeError((result.stderr or result.stdout or "Microphone command failed").strip())
        return result.stdout

    def _get(self, name):
        return _mixer_value(self._command(["amixer", "-c", CARD, "cget", "name=" + name]))

    def _set(self, name, value):
        self._command(["amixer", "-q", "-c", CARD, "cset", "name=" + name, str(value)])

    def _refresh(self):
        cards = self._command(["arecord", "-l"])
        if not re.search(r"card\s+\d+:\s*CM5ES8316\s*\[", cards):
            self._update(available=False, status="unavailable", message="CM5 microphone input not found", settings_busy=False)
            return False
        index = int(self._get("ADC PGA Gain Volume"))
        boost = self._get("Mic Boost Switch")
        if not 0 <= index < len(GAIN_DB) or boost not in ("on", "off"):
            raise ValueError("Unsupported microphone mixer settings")
        values = {"available": True, "settings_busy": False}
        if not self._saved:
            values.update(gain_index=index, gain_db=GAIN_DB[index], boost=boost == "on")
        if not self.snapshot().testing:
            values.update(status="idle", message="Ready to check microphone")
        self._update(**values)
        return True

    def _persist(self):
        state = self.snapshot()
        self.preferences_path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.preferences_path.with_suffix(".tmp")
        temporary.write_text(json.dumps({"version": 1, "gain_index": state.gain_index, "boost": state.boost}) + "\n")
        os.replace(temporary, self.preferences_path)
        self._saved = True

    def _change_setting(self, command, value):
        self._update(settings_busy=True)
        try:
            if not self.snapshot().available and not self._refresh():
                return
            name = "ADC PGA Gain Volume" if command == "gain" else "Mic Boost Switch"
            self._set(name, value if command == "gain" else ("on" if value else "off"))
            actual = self._get(name)
            expected = str(value) if command == "gain" else ("on" if value else "off")
            if actual != expected:
                raise RuntimeError("Microphone setting was not accepted")
            if command == "gain":
                self._update(gain_index=value, gain_db=GAIN_DB[value])
            else:
                self._update(boost=value)
            self._persist()
            testing = self.snapshot().testing
            self._update(status="testing" if testing else "idle",
                         message="Speak normally into the microphone" if testing else "Microphone setting saved")
        finally:
            self._update(settings_busy=False)

    def _start(self):
        if self._process is not None or not self._wanted.is_set() or self._closed.is_set():
            return
        if not self._refresh():
            self._wanted.clear()
            return
        state = self.snapshot()
        self._update(status="starting", message="Starting microphone check", settings_busy=True)
        try:
            if not self._wanted.is_set() or self._closed.is_set():
                return
            self._process = self._popen(
                ["arecord", "-q", "-D", "hw:CARD=CM5ES8316,DEV=0", "-t", "raw",
                 "-f", "S16_LE", "-r", str(RATE), "-c", str(CHANNELS), "--buffer-time=100000"],
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL,
                bufsize=0)
            self._selector = selectors.DefaultSelector()
            for pipe, label in ((self._process.stdout, "pcm"), (self._process.stderr, "error")):
                os.set_blocking(pipe.fileno(), False)
                self._selector.register(pipe, selectors.EVENT_READ, label)
            self._stderr.clear()
            self._partial.clear()
            self._last_pcm = self._clock()
            self._clip_until = 0.0
            self._update(testing=True, status="starting", message="Opening microphone input",
                         peak_dbfs=METER_FLOOR, rms_dbfs=METER_FLOOR, clipping=False, has_signal=False)
            # The first PCM bytes prove hw capture opened successfully. Until then,
            # no codec controls are written: a competing recorder must be left intact.
            while True:
                if not self._wanted.is_set() or self._closed.is_set():
                    return
                if self._poll(measure=False):
                    break
            for name, value in (("Differential Mux", "lin1-rin1"),
                                ("Digital Mic Mux", "dmic disable"),
                                ("ADC Capture Volume", 192),
                                ("ADC PGA Gain Volume", state.gain_index),
                                ("Mic Boost Switch", "on" if state.boost else "off")):
                if not self._wanted.is_set() or self._closed.is_set():
                    return
                self._set(name, value)
                # Drain old-setting PCM while ALSA commands run, never display it.
                self._poll(measure=False)
            self._skip_bytes = STARTUP_FRAMES * CHANNELS * 2
            self._update(message="Speak normally into the microphone")
        finally:
            self._update(settings_busy=False)

    def _consume(self, data):
        self._last_pcm = self._clock()
        if self._skip_bytes:
            skipped = min(len(data), self._skip_bytes)
            self._skip_bytes -= skipped
            data = data[skipped:]
        self._partial.extend(data)
        # 50 ms windows prevent a single large pipe read hiding clipped peaks.
        block_size = RATE // 20 * CHANNELS * 2
        while len(self._partial) >= block_size:
            block = bytes(self._partial[:block_size])
            del self._partial[:block_size]
            peak, rms, clipped = pcm_levels(block)
            if clipped:
                self._clip_until = self._clock() + 1.5
            self._update(status="testing", message="Speak normally into the microphone",
                         peak_dbfs=peak, rms_dbfs=rms,
                         clipping=self._clock() < self._clip_until, has_signal=rms > -60)

    def _poll(self, *, measure=True):
        received_pcm = False
        for key, _ in self._selector.select(timeout=0.03):
            try:
                data = os.read(key.fileobj.fileno(), 16384)
            except BlockingIOError:
                continue
            if not data:
                self._selector.unregister(key.fileobj)
                continue
            if key.data == "pcm":
                received_pcm = True
                self._last_pcm = self._clock()
                if measure:
                    self._consume(data)
            else:
                self._stderr.extend(data)
                del self._stderr[:-4096]
        if self._process.poll() is not None:
            message = self._stderr.decode("utf-8", errors="replace").strip()
            raise RuntimeError(message or "Microphone capture ended unexpectedly")
        if self._clock() - self._last_pcm > STALE_SECONDS:
            raise RuntimeError("No microphone samples received; try the check again")
        return received_pcm

    def _stop(self):
        process, self._process = self._process, None
        selector, self._selector = self._selector, None
        if selector is not None:
            selector.close()
        if process is not None:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=0.5)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=0.5)
            for pipe in (process.stdout, process.stderr):
                if pipe is not None:
                    pipe.close()
        self._partial.clear()
        self._update(testing=False, peak_dbfs=METER_FLOOR, rms_dbfs=METER_FLOOR,
                     clipping=False, has_signal=False)

    def _failure(self, error):
        self._wanted.clear()
        self._stop()
        detail = str(error).lower()
        if "busy" in detail:
            status, message = "busy", "Microphone is in use by another application"
        elif isinstance(error, FileNotFoundError):
            status, message = "unavailable", "Microphone tools are not installed"
        elif "permission" in detail or "access denied" in detail:
            status, message = "error", "Microphone access denied"
        else:
            status, message = "error", str(error).replace("\n", " ")[:180]
        self._update(status=status, message=message, settings_busy=False,
                     **({"available": False} if status == "unavailable" else {}))

    def _worker(self):
        try:
            while not self._closed.is_set():
                try:
                    if self._process is not None and not self._wanted.is_set():
                        self._stop()
                        self._update(status="idle", message="Microphone check stopped")
                    try:
                        command, value = self._commands.get(timeout=0.01 if self._process else 0.05)
                    except queue.Empty:
                        command = None
                    if command == "refresh":
                        self._refresh()
                    elif command == "start":
                        self._start()
                    elif command == "stop":
                        self._stop()
                        self._update(status="idle", message="Microphone check stopped")
                    elif command in ("gain", "boost"):
                        self._change_setting(command, value)
                    if self._process is not None:
                        self._poll()
                except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
                    self._failure(error)
        finally:
            self._stop()
            self._update(status="closed", message="Microphone check closed")
