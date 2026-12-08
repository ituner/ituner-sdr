"""Explicit, capture-only CM5 microphone checks with asynchronous ALSA controls.

The selected ES8316 or USB capture device is used explicitly. Opening a settings page never opens capture;
PCM stays in memory and is never recorded or transmitted. Optional monitoring
uses the application audio handoff only during an explicit check. All subprocess I/O belongs to one background worker.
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
class MicDevice:
    key: str
    card: str
    device: int
    label: str
    usb: bool = False


@dataclass(frozen=True)
class MicSnapshot:
    monitor_enabled: bool = False
    monitoring: bool = False
    devices: tuple = ()
    selected: str = "CM5ES8316:0"
    device_label: str = "CM5 MICROPHONE JACK"
    gain_max: int = 10
    gain_supported: bool = True
    gain_label: str = "0 dB"
    usb: bool = False
    agc_supported: bool = False
    agc: bool = False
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
    match = re.search(r"^\s*: values=(-?\w+)", output, re.MULTILINE)
    if match is None:
        raise ValueError("Microphone mixer returned no value")
    return match.group(1)


class MicrophoneController:
    def __init__(self, *, preferences_path=None, run=None, popen=None, clock=None, monitor=None):
        config = Path(os.environ.get("XDG_CONFIG_HOME", str(Path.home() / ".config")))
        self.preferences_path = Path(preferences_path) if preferences_path else config / "ituner-sdr" / "microphone.json"
        self._monitor = monitor
        self._run = run or subprocess.run
        self._popen = popen or subprocess.Popen
        self._clock = clock or time.monotonic
        self._lock = threading.Lock()
        self._state = MicSnapshot()
        self._device = MicDevice("CM5ES8316:0", CARD, 0, "CM5 MICROPHONE JACK")
        self._gain_control = None
        self._capture_switch = None
        self._agc_control = None
        self._gain_min = 0
        self._profiles = {}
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
            if not isinstance(data, dict):
                return
            if data.get("version") == 2:
                self._profiles = data.get("profiles", {}) if isinstance(data.get("profiles"), dict) else {}
                self._state = replace(self._state, selected=data.get("selected", "CM5ES8316:0"))
                return
            index, boost = data["gain_index"], data["boost"]
            if type(index) is not int or not 0 <= index < len(GAIN_DB) or type(boost) is not bool:
                return
            self._state = replace(self._state, gain_index=index, gain_db=GAIN_DB[index], gain_label=f"{GAIN_DB[index]:g} dB", boost=boost)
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
        if type(index) is not int or not 0 <= index <= self.snapshot().gain_max:
            raise ValueError("Invalid microphone gain step")
        self._queue("gain", index)

    def select_device(self, key):
        self._wanted.clear()
        self._queue("select", key)

    def set_monitor(self, enabled):
        self._queue("monitor", bool(enabled))

    def set_agc(self, enabled):
        self._queue("agc", bool(enabled))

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
        return _mixer_value(self._command(["amixer", "-c", self._device.card, "cget", "name=" + name]))

    def _set(self, name, value):
        self._command(["amixer", "-q", "-c", self._device.card, "cset", "name=" + name, str(value)])

    def _refresh(self):
        cards = self._command(["arecord", "-l"])
        devices = []
        for number, card, label, device in re.findall(r"card\s+(\d+):\s*(\S+)\s*\[([^]]+)\], device\s+(\d+):", cards):
            if card == CARD:
                devices.append(MicDevice(f"{card}:{device}", card, int(device), "CM5 MICROPHONE JACK"))
            else:
                try:
                    self._command(["cat", f"/proc/asound/card{number}/usbid"])
                except RuntimeError:
                    continue
                devices.append(MicDevice(f"{card}:{device}", card, int(device), label.strip(), True))
        self._update(devices=tuple(devices))
        selected = next((d for d in devices if d.key == self.snapshot().selected), None)
        if selected is None:
            self._update(available=False, status="unavailable", message="Selected microphone disconnected. Select an input or refresh.", settings_busy=False)
            return False
        self._device = selected
        self._update(device_label=selected.label, usb=selected.usb)
        if selected.usb:
            return self._refresh_usb()
        self._update(gain_max=len(GAIN_DB)-1, gain_supported=True, agc_supported=False)
        index = int(self._get("ADC PGA Gain Volume"))
        boost = self._get("Mic Boost Switch")
        if not 0 <= index < len(GAIN_DB) or boost not in ("on", "off"):
            raise ValueError("Unsupported microphone mixer settings")
        values = {"available": True, "settings_busy": False}
        if not self._saved:
            values.update(gain_index=index, gain_db=GAIN_DB[index], gain_label=f"{GAIN_DB[index]:g} dB", boost=boost == "on")
        if not self.snapshot().testing:
            values.update(status="idle", message="Ready to check microphone")
        self._update(**values)
        self._restore_profile()
        return True

    def _refresh_usb(self):
        controls = self._command(["amixer", "-c", self._device.card, "controls"])
        names = re.findall(r"name='([^']+)'", controls)
        self._gain_control = next((n for n in names if n.endswith("Capture Volume")), None)
        self._capture_switch = next((n for n in names if n.endswith("Capture Switch")), None)
        self._agc_control = "Auto Gain Control" if "Auto Gain Control" in names else None
        maximum, index = 0, 0
        if self._gain_control:
            info = self._command(["amixer", "-c", self._device.card, "cget", "name="+self._gain_control])
            bounds = re.search(r"min=(-?\d+),max=(-?\d+)", info)
            if not bounds:
                raise ValueError("USB capture gain range unavailable")
            low, high = map(int, bounds.groups())
            self._gain_min = low
            maximum, index = high-low, int(_mixer_value(info))-low
        agc = self._get(self._agc_control) == "on" if self._agc_control else False
        self._update(available=True, settings_busy=False, gain_supported=maximum>0,
                     gain_max=maximum, gain_index=index, gain_label=f"{round(100*index/maximum) if maximum else 0}%",
                     boost=False, agc_supported=bool(self._agc_control), agc=agc,
                     **({} if self.snapshot().testing else dict(status="idle", message="Ready to check USB microphone")))
        self._restore_profile()
        return True

    def _restore_profile(self):
        state = self.snapshot()
        profile = self._profiles.get(state.selected, {})
        if not isinstance(profile, dict):
            return
        index = profile.get("gain_index")
        if type(index) is int and 0 <= index <= state.gain_max:
            self._update(gain_index=index, gain_label=(f"{round(100*index/state.gain_max)}%" if state.usb and state.gain_max else f"{GAIN_DB[index]:g} dB" if not state.usb else "Fixed"),
                         boost=profile.get("boost") is True, agc=profile.get("agc") is True)

    def _persist(self):
        state = self.snapshot()
        self._profiles[state.selected] = {"gain_index":state.gain_index, "boost":state.boost, "agc":state.agc}
        self.preferences_path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.preferences_path.with_suffix(".tmp")
        temporary.write_text(json.dumps({"version":2, "selected":state.selected, "profiles":self._profiles,
                                        "gain_index":state.gain_index, "boost":state.boost}) + "\n")
        os.replace(temporary, self.preferences_path)
        self._saved = True

    def _change_setting(self, command, value):
        self._update(settings_busy=True)
        try:
            if not self.snapshot().available and not self._refresh():
                return
            if self._device.usb:
                name = self._gain_control if command == "gain" else self._agc_control if command == "agc" else None
                if not name:
                    return
                raw = value + self._gain_min if command == "gain" else ("on" if value else "off")
                self._set(name, raw)
                if self._get(name) != str(raw):
                    raise RuntimeError("USB microphone setting was not accepted")
                self._profiles.pop(self.snapshot().selected, None)
                self._refresh_usb()
                self._persist()
                return
            name = "ADC PGA Gain Volume" if command == "gain" else "Mic Boost Switch"
            self._set(name, value if command == "gain" else ("on" if value else "off"))
            actual = self._get(name)
            expected = str(value) if command == "gain" else ("on" if value else "off")
            if actual != expected:
                raise RuntimeError("Microphone setting was not accepted")
            if command == "gain":
                self._update(gain_index=value, gain_db=GAIN_DB[value], gain_label=f"{GAIN_DB[value]:g} dB")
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
            if state.monitor_enabled:
                if self._monitor is None:
                    raise RuntimeError("Microphone monitoring is unavailable")
                self._monitor.start(lambda: self._wanted.is_set() and not self._closed.is_set())
                if not self._wanted.is_set() or self._closed.is_set():
                    return
                self._update(monitoring=True)
            self._process = self._popen(
                ["arecord", "-q", "-D", f"{'plughw' if self._device.usb else 'hw'}:CARD={self._device.card},DEV={self._device.device}", "-t", "raw",
                 "-f", "S16_LE", "-r", str(RATE), "-c", str(CHANNELS), *(["--period-time=5000", "--buffer-time=20000"] if state.monitor_enabled else ["--buffer-time=100000"])],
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
            if self._device.usb:
                settings = [(self._capture_switch, "on")] if self._capture_switch else []
                if self._gain_control:
                    settings.append((self._gain_control, state.gain_index+self._gain_min))
                if self._agc_control:
                    settings.append((self._agc_control, "on" if state.agc else "off"))
            else:
                settings = (("Differential Mux", "lin1-rin1"),
                                ("Digital Mic Mux", "dmic disable"),
                                ("ADC Capture Volume", 192),
                                ("ADC PGA Gain Volume", state.gain_index),
                                ("Mic Boost Switch", "on" if state.boost else "off"))
            for name, value in settings:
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
        if self.snapshot().monitoring and data:
            self._monitor.submit(data)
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
        self._update(monitoring=False)
        process, self._process = self._process, None
        selector, self._selector = self._selector, None
        if selector is not None:
            selector.close()
        try:
            # Close playback before waiting for capture: a draining output must
            # not underrun while arecord takes time to acknowledge termination.
            if self._monitor is not None:
                self._monitor.stop()
        finally:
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
                        command, value = self._commands.get(timeout=0.001 if self._process else 0.05)
                    except queue.Empty:
                        command = None
                    if command == "refresh":
                        self._refresh()
                    elif command == "start":
                        self._start()
                    elif command == "stop":
                        self._stop()
                        self._update(status="idle", message="Microphone check stopped")
                    elif command == "monitor":
                        if not self.snapshot().testing:
                            self._update(monitor_enabled=value)
                    elif command == "select":
                        self._stop()
                        self._saved = False
                        self._update(selected=value, available=False)
                        self._refresh()
                        self._persist()
                    elif command in ("gain", "boost", "agc"):
                        self._change_setting(command, value)
                    if self._process is not None:
                        self._poll()
                except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
                    self._failure(error)
        finally:
            self._stop()
            self._update(status="closed", message="Microphone check closed")
