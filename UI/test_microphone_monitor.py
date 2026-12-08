import threading
import unittest
from types import SimpleNamespace
from unittest.mock import Mock
from microphone_monitor import MicrophoneMonitor

class MonitorTests(unittest.TestCase):
    def setUp(self):
        self.state=SimpleNamespace(lock=threading.Lock(),external_audio=False,
            external_audio_generation=0,external_audio_sink_released=False,
            audio_controls_snapshot=lambda: ({'mute':False},0),
            external_audio_sink_released_snapshot=lambda:True)
        self.ui=Mock(); self.player=self.ui.start_audio_player.return_value
        self.player.poll.return_value=None
        self.player.stdin=None
        self.args=SimpleNamespace(audio=True,audio_rate=12000,output_volume=.5)
        self.monitor=MicrophoneMonitor(self.ui,self.args,self.state)

    def test_handoff_output_format_and_radio_restore(self):
        self.monitor.start(lambda:True)
        self.assertTrue(self.state.external_audio)
        args,channels=self.ui.start_audio_player.call_args.args
        self.assertEqual((args.audio_rate,channels),(48000,2))
        self.assertEqual(self.ui.start_audio_player.call_args.kwargs,{})
        self.assertIsNone(args.output_volume)
        self.monitor.submit(b'\x01\0'*100)
        self.player.write.assert_called_once_with(b'\x01\0'*100)
        self.monitor.stop()
        self.ui.stop_audio_player.assert_called_once_with(self.player)
        self.assertFalse(self.state.external_audio)

    def test_mute_and_disconnected_output(self):
        self.monitor.start(lambda:True)
        self.state.audio_controls_snapshot=lambda:({'mute':True},0)
        self.monitor.submit(b'\x01\0'*10)
        self.player.write.assert_called_with(bytes(20))
        self.player.poll.return_value=1
        with self.assertRaises(RuntimeError): self.monitor.submit(b'\0'*20)
        self.monitor.stop()
        self.assertFalse(self.state.external_audio)

    def test_busy_owner_is_not_replaced(self):
        self.state.external_audio=True
        with self.assertRaises(RuntimeError): self.monitor.start(lambda:True)
        self.monitor.stop()
        self.assertTrue(self.state.external_audio)
        self.ui.start_audio_player.assert_not_called()

    def test_open_failure_releases_ownership(self):
        self.player.poll.return_value=1
        with self.assertRaises(RuntimeError): self.monitor.start(lambda:True)
        self.assertFalse(self.state.external_audio)

    def test_cancel_wait_never_opens_output(self):
        self.state.external_audio_sink_released_snapshot=lambda:False
        self.monitor.start(lambda:False)
        self.monitor.stop()
        self.ui.start_audio_player.assert_not_called()
        self.assertFalse(self.state.external_audio)

    def test_monitor_uses_direct_player_with_small_buffer_request(self):
        self.monitor.start(lambda:True)
        args,_ = self.ui.start_audio_player.call_args.args
        self.assertTrue(args.microphone_monitor)
        self.ui.configure_realtime_audio_path.assert_called_once_with(self.player)
        self.ui.BufferedAudioPlayer.assert_not_called()
        self.monitor.stop()

    def test_blocked_pipe_is_bounded_instead_of_accumulating_delay(self):
        import subprocess
        import sys
        process=subprocess.Popen([sys.executable,'-c','import time; time.sleep(10)'],stdin=subprocess.PIPE)
        self.ui.start_audio_player.return_value=process
        try:
            self.monitor.start(lambda:True)
            with self.assertRaisesRegex(RuntimeError,'too slow'):
                for _ in range(100): self.monitor.submit(bytes(960))
            self.assertLessEqual(len(self.monitor._pending),4800)
        finally:
            process.terminate();process.wait(timeout=2);process.stdin.close()
            self.monitor.stop()
