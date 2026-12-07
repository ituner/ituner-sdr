"""Capture ownership and signal-level checks without CM5 hardware."""
from array import array
import json
import math
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import unittest

from UI.microphone_control import CARD, GAIN_DB, MicrophoneController, pcm_levels


class FakeMixer:
    def __init__(self):
        self.values = {"ADC PGA Gain Volume": "1", "Mic Boost Switch": "off"}
        self.calls = []
        self.available = True
        self.block_control = None
        self.entered = threading.Event()
        self.release = threading.Event()

    def __call__(self, args, **kwargs):
        self.calls.append(args)
        if args == ["arecord", "-l"]:
            text = "card 2: CM5ES8316 [CM5-ES8316], device 0: capture\n" if self.available else "card 0: USB [USB Audio]\n"
        else:
            name = next(arg[5:] for arg in args if arg.startswith("name="))
            if "cset" in args:
                if name == self.block_control:
                    self.entered.set()
                    self.release.wait(2)
                self.values[name] = args[-1]
                text = ""
            else:
                text = "  : values=" + self.values[name] + "\n"
        return subprocess.CompletedProcess(args, 0, stdout=text, stderr="")


class CaptureFactory:
    def __init__(self, script=None):
        self.script = script or (
            "import sys,time,struct\n"
            "sys.stdout.buffer.write(struct.pack('<h',32767)*24000);sys.stdout.buffer.flush()\n"
            "while True:\n"
            " sys.stdout.buffer.write(struct.pack('<h',1000)*4800);sys.stdout.buffer.flush();time.sleep(.05)\n"
        )
        self.commands = []
        self.processes = []

    def __call__(self, args, **kwargs):
        self.commands.append(args)
        process = subprocess.Popen([sys.executable, "-u", "-c", self.script], **kwargs)
        self.processes.append(process)
        return process


class MicrophoneControlTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name) / "microphone.json"
        self.mixer = FakeMixer()
        self.capture = CaptureFactory()
        self.controllers = []

    def controller(self, **kwargs):
        controller = MicrophoneController(preferences_path=self.path, run=self.mixer,
                                          popen=kwargs.pop("popen", self.capture), **kwargs)
        self.controllers.append(controller)
        return controller

    def tearDown(self):
        self.mixer.release.set()
        for controller in self.controllers:
            controller.close(wait=True)
        for process in self.capture.processes:
            self.assertIsNotNone(process.poll(), "capture child leaked")
        self.temp.cleanup()

    def wait_for(self, predicate, timeout=3):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if predicate():
                return
            time.sleep(.01)
        self.fail("Timed out waiting for microphone state")

    def test_levels_cover_silence_full_scale_and_rms(self):
        self.assertEqual(pcm_levels(b'\0' * 40), (-90.0, -90.0, False))
        # Explicit little-endian fixture, independent of host native endianness.
        peak, rms, clipped = pcm_levels(b'\x00\x40\x00\xc0' * 20)
        self.assertAlmostEqual(peak, -6.0206, places=3)
        self.assertAlmostEqual(rms, peak)
        self.assertFalse(clipped)
        self.assertTrue(pcm_levels(b'\x00\x80')[2])

    def test_open_refresh_never_captures_or_mutates_hardware(self):
        self.mixer.values["ADC PGA Gain Volume"] = "4"
        self.mixer.values["Mic Boost Switch"] = "on"
        c = self.controller()
        self.assertEqual(self.mixer.calls, [])
        c.refresh()
        self.wait_for(lambda: c.snapshot().available)
        self.assertEqual(c.snapshot().gain_db, 7.0)
        self.assertTrue(c.snapshot().boost)
        self.assertFalse(self.capture.commands)
        self.assertFalse(any("cset" in call for call in self.mixer.calls))

    def test_missing_codec_never_falls_back_to_other_microphone(self):
        self.mixer.available = False
        c = self.controller()
        c.start_test()
        self.wait_for(lambda: c.snapshot().status == "unavailable")
        self.assertFalse(self.capture.commands)
        self.assertFalse(c.snapshot().testing)

    def test_gain_is_verified_and_persisted_without_playback_controls(self):
        c = self.controller()
        c.set_gain(2)
        self.wait_for(self.path.exists)
        self.assertEqual(c.snapshot().gain_db, 2.5)
        self.assertEqual(json.loads(self.path.read_text())["gain_index"], 2)
        written = [next(x for x in call if x.startswith("name=")) for call in self.mixer.calls if "cset" in call]
        self.assertEqual(written, ["name=ADC PGA Gain Volume"])
        self.assertFalse(self.capture.commands)

    def test_invalid_gain_and_boost_are_rejected(self):
        c = self.controller()
        for value in [-1, 11, float("nan"), True]:
            with self.assertRaises(ValueError):
                c.set_gain(value)
        with self.assertRaises(ValueError):
            c.set_boost("on")

    def test_saved_settings_survive_refresh_and_apply_only_on_start(self):
        self.path.write_text(json.dumps({"gain_index": 2, "boost": False}))
        self.mixer.values.update({"ADC PGA Gain Volume": "0", "Mic Boost Switch": "on"})
        c = self.controller()
        c.refresh()
        self.wait_for(lambda: c.snapshot().available)
        self.assertEqual(c.snapshot().gain_index, 2)
        self.assertEqual(self.mixer.values["ADC PGA Gain Volume"], "0")
        c.start_test()
        self.wait_for(lambda: c.snapshot().status == "testing")
        self.assertEqual(self.mixer.values["ADC PGA Gain Volume"], "2")
        self.assertEqual(self.mixer.values["Mic Boost Switch"], "off")
        self.assertIn("hw:CARD=CM5ES8316,DEV=0", self.capture.commands[0])
        self.assertNotIn("aplay", str(self.mixer.calls + self.capture.commands))

    def test_meter_discards_startup_transient_and_stop_releases_child(self):
        c = self.controller()
        c.start_test()
        self.wait_for(lambda: c.snapshot().status == "testing")
        self.assertFalse(c.snapshot().clipping)
        self.assertAlmostEqual(c.snapshot().peak_dbfs, 20 * math.log10(1000/32768), places=3)
        c.stop_test()
        self.wait_for(lambda: not c.snapshot().testing)
        self.assertIsNotNone(self.capture.processes[0].poll())
        self.assertEqual(c.snapshot().peak_dbfs, -90.0)

    def test_busy_capture_reports_busy_without_claiming_live_signal(self):
        capture = CaptureFactory("import sys\nsys.stderr.write('audio open error: Device or resource busy\\n')\nsys.exit(1)")
        c = self.controller(popen=capture)
        c.start_test()
        self.wait_for(lambda: c.snapshot().status == "busy")
        self.assertFalse(c.snapshot().testing)
        self.assertFalse(c.snapshot().has_signal)
        self.assertIsNotNone(capture.processes[0].poll())
        self.assertFalse(any("cset" in call for call in self.mixer.calls))

    def test_capture_eof_does_not_leave_frozen_live_meter(self):
        c = self.controller(popen=CaptureFactory("pass"))
        c.start_test()
        self.wait_for(lambda: c.snapshot().status == "error")
        self.assertIn("ended unexpectedly", c.snapshot().message)
        self.assertFalse(c.snapshot().testing)

    def test_stalled_capture_clears_meter_and_releases_child(self):
        capture = CaptureFactory("import time\ntime.sleep(10)")
        c = self.controller(popen=capture)
        c.start_test()
        self.wait_for(lambda: c.snapshot().status == "error", timeout=3)
        self.assertIn("No microphone samples", c.snapshot().message)
        self.assertFalse(c.snapshot().testing)
        self.assertIsNotNone(capture.processes[0].poll())

    def test_clipping_is_held_then_clears_with_fresh_samples(self):
        clock = [100.0]
        capture = CaptureFactory(
            "import sys,time,struct\n"
            "sys.stdout.buffer.write(struct.pack('<h',0)*24000);sys.stdout.buffer.flush()\n"
            "for _ in range(20):\n"
            " sys.stdout.buffer.write(struct.pack('<h',1000)*4800);sys.stdout.buffer.flush();time.sleep(.05)\n"
            "sys.stdout.buffer.write(struct.pack('<h',32767)*4800);sys.stdout.buffer.flush()\n"
            "while True:\n"
            " sys.stdout.buffer.write(struct.pack('<h',1000)*4800);sys.stdout.buffer.flush();time.sleep(.05)\n")
        c = self.controller(popen=capture, clock=lambda: clock[0])
        c.start_test()
        self.wait_for(lambda: c.snapshot().clipping)
        clock[0] += 1.6
        self.wait_for(lambda: not c.snapshot().clipping)
        self.assertTrue(c.snapshot().testing)

    def test_stop_during_startup_prevents_late_capture(self):
        self.mixer.block_control = "ADC Capture Volume"
        c = self.controller()
        c.start_test()
        self.assertTrue(self.mixer.entered.wait(1))
        before = time.monotonic()
        c.stop_test()
        self.assertLess(time.monotonic() - before, .1)
        self.mixer.release.set()
        self.wait_for(lambda: c.snapshot().status == "idle")
        self.assertIsNotNone(self.capture.processes[0].poll())
        writes = [next(x for x in call if x.startswith("name=")) for call in self.mixer.calls if "cset" in call]
        self.assertEqual(writes[-1], "name=ADC Capture Volume")

    def test_cancel_before_capture_claim_never_changes_controls(self):
        capture = CaptureFactory("import time\ntime.sleep(10)")
        c = self.controller(popen=capture)
        c.start_test()
        self.wait_for(lambda: c.snapshot().testing)
        c.stop_test()
        self.wait_for(lambda: not c.snapshot().testing)
        self.assertFalse(any("cset" in call for call in self.mixer.calls))
        self.assertIsNotNone(capture.processes[0].poll())

    def test_refresh_has_pending_state_until_read_completes(self):
        original = self.mixer
        entered, release = threading.Event(), threading.Event()
        def delayed(*args, **kwargs):
            entered.set()
            release.wait(1)
            return original(*args, **kwargs)
        c = self.controller()
        c._run = delayed
        c.refresh()
        self.assertTrue(entered.wait(1))
        self.assertEqual(c.snapshot().status, "checking")
        self.assertTrue(c.snapshot().settings_busy)
        release.set()
        self.wait_for(lambda: c.snapshot().available)
        self.assertFalse(c.snapshot().settings_busy)
        self.assertEqual(c.snapshot().status, "idle")

    def test_close_releases_live_capture(self):
        c = self.controller()
        c.start_test()
        self.wait_for(lambda: c.snapshot().status == "testing")
        c.close(wait=True)
        self.assertFalse(c._thread.is_alive())
        self.assertFalse(c.snapshot().testing)
        self.assertIsNotNone(self.capture.processes[0].poll())

    def test_broken_preferences_do_not_apply_invalid_gain(self):
        self.path.write_text('{"gain_index": 100, "boost": "true"}')
        c = self.controller()
        self.assertEqual(c.snapshot().gain_index, 1)
        self.assertFalse(c.snapshot().boost)


if __name__ == "__main__":
    unittest.main()

class USBMixer(FakeMixer):
    def __init__(self):
        super().__init__()
        self.usb = True
        self.values.update({'Mic Capture Volume':'4', 'Mic Capture Switch':'on', 'Auto Gain Control':'off'})

    def __call__(self, args, **kwargs):
        if args == ['arecord', '-l']:
            self.calls.append(args)
            return subprocess.CompletedProcess(args,0,stdout='card 2: CM5ES8316 [CM5-ES8316], device 0: capture\n'+('card 3: Set [C-Media USB Headphone Set], device 0: USB Audio\n' if self.usb else ''),stderr='')
        if args[0] == 'cat':
            return subprocess.CompletedProcess(args,0,stdout='0d8c:000c',stderr='')
        if args[-1] == 'controls':
            return subprocess.CompletedProcess(args,0,stdout="name='Mic Capture Volume'\nname='Mic Capture Switch'\nname='Auto Gain Control'",stderr='')
        result = super().__call__(args, **kwargs)
        if 'cget' in args and 'name=Mic Capture Volume' in args:
            result.stdout = '; min=0,max=16,step=0\n'+result.stdout
        return result


class USBMicrophoneTests(unittest.TestCase):
    controller = MicrophoneControlTests.controller
    wait_for = MicrophoneControlTests.wait_for
    tearDown = MicrophoneControlTests.tearDown

    def setUp(self):
        MicrophoneControlTests.setUp(self)
        self.mixer = USBMixer()

    def test_usb_selection_gain_capture_and_switch_cleanup(self):
        c=self.controller(); c.refresh()
        self.wait_for(lambda: len(c.snapshot().devices)==2)
        c.select_device('Set:0')
        self.wait_for(lambda: c.snapshot().usb and c.snapshot().available)
        self.assertEqual(c.snapshot().gain_max,16)
        self.assertEqual(c.snapshot().gain_label,'25%')
        c.set_gain(5)
        self.wait_for(lambda: c.snapshot().gain_index==5)
        self.assertEqual(self.mixer.values['Mic Capture Volume'],'5')
        c.set_agc(True)
        self.wait_for(lambda: c.snapshot().agc)
        c.start_test(); self.wait_for(lambda: c.snapshot().status=='testing')
        self.assertIn('plughw:CARD=Set,DEV=0',self.capture.commands[-1])
        self.assertGreater(c.snapshot().peak_dbfs,-60)
        c.select_device('CM5ES8316:0')
        self.wait_for(lambda: not c.snapshot().usb and c.snapshot().available)
        self.assertFalse(c.snapshot().testing)
        self.assertIsNotNone(self.capture.processes[-1].poll())
        self.assertFalse(any('Playback' in str(call) for call in self.mixer.calls))

    def test_unplug_does_not_fall_back_to_onboard(self):
        c=self.controller(); c.select_device('Set:0')
        self.wait_for(lambda: c.snapshot().usb)
        self.mixer.usb=False; c.refresh()
        self.wait_for(lambda: c.snapshot().status=='unavailable')
        self.assertEqual(c.snapshot().selected,'Set:0')
        c.start_test(); time.sleep(.1)
        self.assertFalse(self.capture.commands)

    def test_usb_busy_does_not_change_any_mixer_control(self):
        capture=CaptureFactory("import sys\nsys.stderr.write('Device or resource busy');sys.exit(1)")
        c=self.controller(popen=capture); c.select_device('Set:0')
        self.wait_for(lambda:c.snapshot().usb)
        self.mixer.calls.clear();c.start_test()
        self.wait_for(lambda:c.snapshot().status=='busy')
        self.assertFalse(any('cset' in args for args in self.mixer.calls))

    def test_usb_preference_restores_selection_and_gain(self):
        c=self.controller(); c.select_device('Set:0')
        self.wait_for(lambda:c.snapshot().usb)
        c.set_gain(6);self.wait_for(lambda:c.snapshot().gain_index==6 and self.path.exists())
        c.close(wait=True)
        self.mixer.values['Mic Capture Volume']='0'
        d=self.controller();d.refresh()
        self.wait_for(lambda:d.snapshot().available)
        self.assertEqual(d.snapshot().selected,'Set:0')
        self.assertEqual(d.snapshot().gain_index,6)
        self.assertEqual(self.mixer.values['Mic Capture Volume'],'0')
        d.start_test();self.wait_for(lambda:d.snapshot().status=='testing')
        self.assertEqual(self.mixer.values['Mic Capture Volume'],'6')

    def test_monitor_gets_pcm_only_during_explicit_check(self):
        from unittest.mock import Mock
        sink=Mock()
        c=self.controller(monitor=sink); c.select_device('Set:0')
        self.wait_for(lambda:c.snapshot().usb)
        c.set_monitor(True); self.wait_for(lambda:c.snapshot().monitor_enabled)
        sink.start.assert_not_called()
        c.start_test(); self.wait_for(lambda:c.snapshot().status=='testing')
        sink.start.assert_called_once()
        self.assertTrue(sink.submit.called)
        self.assertTrue(c.snapshot().monitoring)
        c.stop_test(); self.wait_for(lambda:not c.snapshot().testing)
        self.assertFalse(c.snapshot().monitoring)
        self.assertTrue(sink.stop.called)

    def test_stopped_state_waits_for_monitor_output_release(self):
        from unittest.mock import Mock
        sink=Mock(); entered=threading.Event(); release=threading.Event()
        c=self.controller(monitor=sink); c.set_monitor(True)
        self.wait_for(lambda:c.snapshot().monitor_enabled)
        c.start_test();self.wait_for(lambda:c.snapshot().status=='testing')
        capture_process = c._process
        sink.stop.side_effect=lambda:(entered.set(),release.wait(2))
        try:
            c.stop_test();self.assertTrue(entered.wait(2))
            self.assertTrue(c.snapshot().testing)
            self.assertIsNone(capture_process.poll(), "Capture stopped before playback closed")
        finally:release.set()
        self.wait_for(lambda:not c.snapshot().testing)
