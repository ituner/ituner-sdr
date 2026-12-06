import io
import struct
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from audio_history import AudioHistory, TunedPCM


def pcm(*samples):
    return struct.pack(f"<{len(samples)}h", *samples)


class AudioHistoryTests(unittest.TestCase):
    def setUp(self):
        self.history = AudioHistory()
        self.owner = object()
        self.history.bind(self.owner, "receiver")

    def write(self, now, *samples, muted=False, tuned_khz=None):
        return self.history.speaker_pcm(self.owner, pcm(*samples), 200, 1, now, muted=muted,
                                        tuned_khz=tuned_khz)

    def test_replays_selected_sample_and_keeps_recording_live(self):
        self.assertEqual(self.write(0, 1, 2, 3, 4), pcm(1, 2, 3, 4))
        self.write(.02, 5, 6, 7, 8)
        self.assertTrue(self.history.start(.01, .04))
        self.assertEqual(self.write(.04, 9, 10, 11, 12), pcm(3, 4, 5, 6))
        cursor, finished = self.history.tick(.04)
        self.assertAlmostEqual(cursor, .01)
        self.assertFalse(finished)
        self.assertAlmostEqual(self.history.tick(.05)[0], .02)
        self.assertEqual(self.write(.06, 13, 14, 15, 16), pcm(7, 8, 0, 0))
        self.assertAlmostEqual(self.history.tick(.065)[0], .035)
        self.assertEqual(self.history.tick(.07), (None, True))
        self.assertEqual(self.history.tick(.07), (None, False))
        self.assertTrue(self.history.start(.04, .08))
        self.assertEqual(self.write(.08, 17, 18, 19, 20), pcm(9, 10, 11, 12))

    def test_records_mute_and_keeps_replay_muted_at_the_output(self):
        self.write(0, 1, 2)
        self.write(.01, 3, 4, muted=True)
        self.assertTrue(self.history.start(0, .02))
        self.assertEqual(self.write(.02, 5, 6, muted=True), pcm(0, 0))
        self.assertEqual(self.write(.03, 7, 8), pcm(0, 0))

    def test_source_change_and_late_close_leave_only_current_owner(self):
        self.write(0, 1, 2)
        new_owner = object()
        self.history.bind(new_owner, "next receiver")
        self.history.unbind(self.owner)
        self.write(.01, 3, 4)
        self.assertFalse(self.history.can_play(0, .02))
        self.history.speaker_pcm(new_owner, pcm(5, 6), 200, 1, .02)
        self.assertTrue(self.history.can_play(.02, .025))

    def test_age_and_byte_limit(self):
        self.history = AudioHistory(seconds=1, max_bytes=4)
        self.history.bind(self.owner, "receiver")
        self.write(0, 1, 2)
        self.write(.01, 3, 4)
        self.assertFalse(self.history.can_play(0, .01))
        self.assertTrue(self.history.can_play(.01, .01))
        self.history.tick(1.1)
        self.assertFalse(self.history.can_play(.01, 1.1))

    def test_gap_is_silent_and_mono_blocks_can_play_in_stereo(self):
        self.write(0, 100, 200)
        self.write(.02, 300, 400)
        self.assertTrue(self.history.start(.005, .03))
        output = self.history.speaker_pcm(self.owner, pcm(9, 9, 9, 9, 9, 9, 9, 9), 200, 2, .03)
        self.assertEqual(output, pcm(200, 200, 0, 0, 0, 0, 300, 300))

    def test_scrub_reverses_and_resumes_at_the_latest_cue_while_held(self):
        for frame in range(0, 200, 4):
            self.write(frame / 200, *range(frame, frame + 4))
        self.history.begin_scrub(.25, 1.0)
        self.history.scrub_to(.41, 1.02)
        self.assertEqual(self.write(1.02, 500, 500, 500, 500), pcm(82, 83, 84, 85))
        self.history.scrub_to(.25, 1.04)
        self.assertEqual(self.write(1.04, 500, 500, 500, 500), pcm(50, 49, 48, 47))
        self.assertEqual(self.history.tick(1.04), (None, False))
        self.history.scrub_to(.25, 1.08)  # Identical touch reports do not defer playback.
        self.assertEqual(self.write(1.09, 500, 500, 500, 500), pcm(50, 51, 52, 53))
        self.assertAlmostEqual(self.history.tick(1.09)[0], .25)
        self.assertAlmostEqual(self.history.tick(1.10)[0], .26)
        self.assertTrue(self.history.end_scrub(1.10))
        self.assertEqual(self.write(1.11, 500, 500, 500, 500), pcm(54, 55, 56, 57))

    def test_scrub_uses_latest_target_caps_large_jumps_and_plays_on_release(self):
        for frame in range(0, 200, 4):
            self.write(frame / 200, *range(frame, frame + 4))
        self.history.begin_scrub(.25, 1.0)
        self.history.scrub_to(.30, 1.001)
        self.history.scrub_to(.88, 1.002)
        self.assertEqual(self.write(1.02, 500, 500, 500, 500), pcm(176, 180, 184, 188))
        self.assertTrue(self.history.end_scrub(1.021))
        self.assertEqual(self.write(1.04, 500, 500, 500, 500), pcm(176, 177, 178, 179))

    def test_grabbing_current_thumb_keeps_the_existing_playback_position(self):
        self.write(0, 1, 2, 3, 4)
        self.write(.02, 5, 6, 7, 8)
        self.assertTrue(self.history.start(0, .04))
        self.assertEqual(self.write(.04, 10, 10, 10, 10), pcm(1, 2, 3, 4))
        self.history.begin_scrub(.015, .05, keep_playing=True)
        self.assertTrue(self.history.end_scrub(.055))
        self.assertEqual(self.write(.06, 10, 10, 10, 10), pcm(5, 6, 7, 8))

    def test_recorded_tune_follows_the_replay_cursor_across_a_retune(self):
        self.write(0, 1, 2, tuned_khz=7100)
        self.write(.01, 3, 4)
        self.write(.02, 5, 6, tuned_khz=9500)
        self.assertTrue(self.history.start(.005, .03))
        self.assertEqual(self.history.frequency_at(.005), 7100)
        self.write(.03, 7, 8, tuned_khz=12000)
        cursor, _ = self.history.tick(.038)
        self.assertIsNone(self.history.frequency_at(cursor))
        self.write(.04, 9, 10, tuned_khz=12000)
        cursor, _ = self.history.tick(.046)
        self.assertEqual(self.history.frequency_at(cursor), 9500)
        self.assertEqual(self.history.frequency_at(.035), 12000)

    def test_partial_packet_across_retune_keeps_pcm_and_omits_the_tuning_label(self):
        from kiwi_gl_display import BufferedAudioPlayer

        args = SimpleNamespace(audio_rate=200)
        with patch("kiwi_gl_display.start_audio_player", return_value=None), \
                patch("kiwi_gl_display.selected_audio_backend", return_value="pipewire"), \
                patch("kiwi_gl_display.threading.Thread"):
            player = BufferedAudioPlayer(args, 1)
        player.packet_bytes = 4
        player.max_packets = 4
        player.submit(pcm(1), tuned_khz=7100)
        player.submit(pcm(2, 3, 4), tuned_khz=9500)
        first, second = [packet for packet, _silence in player.packets]
        self.assertEqual(first, pcm(1, 2))
        self.assertNotIsInstance(first, TunedPCM)
        self.assertEqual(second, pcm(3, 4))
        self.assertEqual(second.tuned_khz, 9500)

    def test_buffered_player_replays_through_its_existing_sink(self):
        from kiwi_gl_display import BufferedAudioPlayer, SharedState

        state = SharedState("127.0.0.1:8073", 7100, 6, -95, 142, 245, 4, "am", False)
        state.audio_history = self.history
        player = BufferedAudioPlayer.__new__(BufferedAudioPlayer)
        player.state = state
        player.audio_history = self.history
        player.rate = 200
        player.channels = 1
        player.player = SimpleNamespace(stdin=io.BytesIO())
        player._smooth_concealment_edge = lambda audio, *args: audio
        player._bind_history()
        with patch("kiwi_gl_display.time.monotonic", side_effect=(0, .01, .02)):
            player._write(TunedPCM(pcm(1, 2), 7100))
            self.assertTrue(self.history.start(0, .01))
            player._write(TunedPCM(pcm(3, 4), 9500))
            player._write(pcm(5, 6))
        self.assertEqual(player.player.stdin.getvalue(), pcm(1, 2, 1, 2, 5, 6))
        self.assertEqual(self.history.frequency_at(.001), 7100)
        self.assertEqual(self.history.frequency_at(.011), 9500)


if __name__ == "__main__":
    unittest.main()
