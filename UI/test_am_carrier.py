import queue
import random
import struct
import threading
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from am_carrier import CarrierSearch, carrier_available, carrier_peak, rf_view_center_hz
import kiwi_gl_display as ui


def rf_frame(center_khz, zoom, carrier_hz, sequence, cap=14, bandwidth=30000000,
             neighbour=None, noise=False, broad=False, peak_top=210):
    zoom = min(zoom, cap)
    bin_hz = bandwidth / (1024 * 2**zoom)
    start = max(0, round((center_khz*1000 - bin_hz*512) * (1024 * 2**14) / bandwidth))
    start = min(start, (1024 << 14) - (1024 << (14-zoom)))
    first = start * bandwidth / (1024 * 2**14)
    rng = random.Random(sequence)
    row = []
    for i in range(1024):
        value = 110 + rng.randrange(-2, 3)
        for hz in (() if noise else (carrier_hz,) + (() if neighbour is None else (neighbour,))):
            distance = (first + i*bin_hz - hz) / bin_hz
            value = max(value, peak_top - (1 if broad else 45) * distance**2)
        row.append(max(0, min(255, round(value))))
    return b'W/F\0' + struct.pack('<III', start, zoom, sequence) + bytes(row)


def complete(search, now=1, zoom=14, center_khz=10000, carrier_hz=10000037, **kwargs):
    result = None
    for sequence in range(1, 25):
        candidate = search.feed(rf_frame(center_khz, zoom, carrier_hz, sequence, **kwargs),
                                30000000, 14, zoom, center_khz, now + sequence*.04)
        if candidate is not None:
            result = candidate
        if not search.active:
            break
    return result


class CarrierTests(unittest.TestCase):
    def test_acquisition_at_live_native_zoom(self):
        for zoom, tolerance in ((8, 40), (11, 6), (14, 2)):
            for offset in (-1437, -37, 0, 37, 1487):
                with self.subTest(zoom=zoom, offset=offset):
                    search = CarrierSearch()
                    search.start(10000, 9800, ('rx', 1), 1)
                    found = complete(search, zoom=zoom, center_khz=10000.1 + offset / 1000,
                                     carrier_hz=10000000 + offset)
                    self.assertIsNotNone(found)
                    self.assertLess(abs(found*1000 - (10000000+offset)), tolerance)
                    self.assertFalse(search.active)
                    self.assertEqual(search.status, 'READY')

    def test_noise_broad_signal_and_equal_competing_carriers_do_not_tune(self):
        same_bin_phase = 10000037 + 400 * 30000000 / (1024 * 2**14)
        for options in ({'noise': True}, {'broad': True}, {'neighbour': same_bin_phase}):
            with self.subTest(options=options):
                search = CarrierSearch()
                search.start(10000, 9800, ('rx',), 1)
                self.assertIsNone(complete(search, **options))
                self.assertTrue(search.active)
                self.assertFalse(search.poll(('rx',), 11))
                self.assertEqual(search.status, 'NO CARRIER')

    def test_strong_adjacent_station_outside_search_window_is_ignored(self):
        search = CarrierSearch()
        search.start(10000, 9800, (), 1)
        found = complete(search, neighbour=10005000)
        self.assertAlmostEqual(found, 10000.037, places=3)

    def test_carrier_outside_capture_does_not_tune(self):
        search = CarrierSearch()
        search.start(10000, 9800, (), 1)
        self.assertIsNone(complete(search, carrier_hz=10004000))

    def test_isolated_carriers_outside_the_passband_are_offered_in_the_live_view(self):
        for offset in (-4750, -1400, 1400, 4750):
            with self.subTest(offset=offset):
                search = CarrierSearch()
                search.start(10000, 800, (), 1)
                found = complete(search, zoom=10, carrier_hz=10000000 + offset)
                self.assertIsNotNone(found)
                self.assertLess(abs(found * 1000 - (10000000 + offset)), 15)

    def test_clear_nearby_carrier_beats_an_equally_strong_distant_peak(self):
        search = CarrierSearch()
        search.start(10000, 3200, (), 1)
        found = complete(search, zoom=10, carrier_hz=10000300, neighbour=10004800)
        self.assertAlmostEqual(found, 10000.300, delta=.015)

    def test_equal_wide_candidates_or_carriers_beyond_the_cap_are_not_offered(self):
        zoom = 10
        bin_hz = 30000000 / (1024 * 2**zoom)
        for carrier, neighbour in ((10003600, 10003600 - 320 * bin_hz), (10007000, None)):
            search = CarrierSearch()
            search.start(10000, 2200, (), 1)
            self.assertIsNone(complete(search, zoom=zoom, carrier_hz=carrier, neighbour=neighbour))

    def test_wide_detection_accepts_a_stable_narrow_clipped_peak(self):
        search = CarrierSearch()
        search.start(10000, 1000, (), 1)
        found = complete(search, zoom=10, carrier_hz=10004200, peak_top=270)
        self.assertAlmostEqual(found, 10004.200, delta=.030)

    def test_wide_results_wait_for_agreement_and_do_not_average_different_carriers(self):
        search = CarrierSearch()
        search.start(10000, 1000, (), 1)
        for window, hz in enumerate((10004200, 9995800, 10004200, 10004200)):
            for sequence in range(window * 5, (window + 1) * 5):
                search.feed(rf_frame(10000, 10, hz, sequence), 30000000, 14, 10, 10000, 1 + sequence * .04)
            if window < 3:
                self.assertIsNone(search.result_hz)
        self.assertAlmostEqual(search.result_hz, 10004200, delta=15)

    def test_coarse_view_offers_a_rounded_candidate_after_three_clear_estimates(self):
        for zoom in (6, 7):
            with self.subTest(zoom=zoom):
                search = CarrierSearch()
                search.start(10000, 1200, (), 1)
                for sequence in range(1, 16):
                    frame = rf_frame(10000, zoom, 10004470, sequence)
                    search.feed(frame, 30000000, 14, zoom, 10000, 1 + sequence * .04)
                    if sequence < 15:
                        self.assertIsNone(search.result_hz)
                self.assertTrue(search.approximate)
                self.assertEqual(search.result_hz % 100, 0)
                self.assertAlmostEqual(search.result_hz, 10004470, delta=100)

    def test_coarse_view_rejects_a_weak_peak_without_enough_prominence(self):
        search = CarrierSearch()
        search.start(10000, 1200, (), 1)
        self.assertIsNone(complete(search, zoom=6, carrier_hz=10000300, peak_top=127))

    def test_transient_spike_is_not_a_carrier(self):
        frame = rf_frame(10000, 11, 10000037, 1)
        start = struct.unpack_from('<I', frame, 4)[0]
        bin_hz = 30000000 / (1024 * 2**11)
        first = start * 30000000 / (1024 * 2**14)
        self.assertIsNone(carrier_peak([frame[16:]] + [bytes([110]*1024)]*4,
                                       first, bin_hz, 10000000, 2500))

    def test_stale_duplicate_wrong_zoom_pan_and_compressed_rows_are_rejected(self):
        search = CarrierSearch()
        search.start(10000, 9800, (), 1)
        frame = rf_frame(10000, 11, 10000037, 10)
        search.feed(frame, 30000000, 14, 11, 10000, 1.1)
        for message in (frame, rf_frame(10000, 11, 10000037, 9),
                        rf_frame(10000, 14, 10000037, 11),
                        rf_frame(10005, 11, 10000037, 11),
                        frame[:8] + struct.pack('<I', 11 | 0x10000) + frame[12:],
                        b'bad', frame[:-1]):
            search.feed(message, 30000000, 14, 11, 10000, 1.2)
            self.assertEqual(len(search.rows), 1)

    def test_sequence_wrap_and_32mhz_receiver_metadata(self):
        search = CarrierSearch()
        search.start(10000, 9800, (), 1)
        for seq in (0xfffffffe, 0xffffffff, 0, 1):
            search.feed(rf_frame(10000, 11, 10000037, seq, bandwidth=32000000),
                        32000000, 14, 11, 10000, 1.2)
        self.assertEqual(len(search.rows), 4)

    def test_search_and_restoration_respect_sampling_band_edges(self):
        self.assertEqual(rf_view_center_hz(60000, 30000000, 0), 15000000)
        self.assertEqual(rf_view_center_hz(29990000, 30000000, 6), 29765625)
        self.assertEqual(rf_view_center_hz(10000000, 30000000, 6), 10000000)
        for frequency in (1.0, 29999.0):
            search = CarrierSearch()
            search.start(frequency, 9800, (), 1)
            found = complete(search, center_khz=frequency, carrier_hz=frequency*1000+37)
            self.assertIsNotNone(found)
            self.assertLess(abs(found*1000 - frequency*1000 - 37), 2)

    def test_context_change_cancels_without_failure_notice(self):
        search = CarrierSearch()
        search.start(10000, 9800, ('rx1',), 1)
        self.assertFalse(search.poll(('rx2',), 1.1))
        self.assertEqual(search.status, '')

    def test_only_plain_am_family_is_available(self):
        for mode in ('AM', 'AMN', 'AMW'):
            self.assertTrue(carrier_available(mode))
        for mode in ('SAM', 'SAL', 'SAU', 'SAS', 'QAM', 'USB', 'LSB', 'CW', 'IQ', 'DRM', 'NBFM'):
            self.assertFalse(carrier_available(mode))
        for source in ('fmdx', 'openwebrx', 'rtl-sdr', 'airspy-hf'):
            self.assertFalse(carrier_available('AM', source))


class IntegrationTests(unittest.TestCase):
    def setUp(self):
        self.now = 100.0
        clock = patch.object(ui.time, 'monotonic', side_effect=lambda: self.now)
        clock.start()
        self.addCleanup(clock.stop)

    def feed(self, state, sequence, source_zoom=14, center=None, **kwargs):
        _server, freq, _zoom, _level, view, server = state.snapshot()
        center = freq if center is None else center
        message = rf_frame(center, source_zoom, 10000037, sequence, **kwargs)
        return state.feed_carrier_frame(message, 30000000, 14, source_zoom, center, (server, view))

    def begin_idle(self, state):
        self.feed(state, 0)
        self.now += .29
        self.feed(state, 1)
        self.assertFalse(state.carrier_search.active)
        self.now += .02
        self.feed(state, 2)
        self.assertTrue(state.carrier_search.active)

    def prepare(self, state):
        self.begin_idle(state)
        for seq in range(3, 30):
            self.now += .04
            self.feed(state, seq)
            if not state.carrier_search.active:
                break
        self.assertTrue(state.carrier_ready_snapshot())
        self.assertFalse(state.carrier_search.active)

    def state(self, zoom=14):
        state = ui.SharedState('http://example.test:8073', 10000, zoom, -95,
                               142, 245, 3, 'am', False)
        state.connection_streams = {'audio': True, 'waterfall': True}
        return state

    def test_tuning_preserves_cuts_zoom_and_visible_rf_center_without_channel_snap(self):
        state = self.state()
        state.set_filter(-1900, 5100)
        before = state.radio_snapshot()
        self.prepare(state)
        self.assertEqual(state.snapshot()[1:3], (10000, 14))
        self.assertIsNone(state.take_carrier_result())
        self.assertTrue(ui.carrier_button_visible(state))
        self.assertTrue(state.apply_prepared_carrier())
        self.assertEqual(state.snapshot()[1:3], (10000.037, 14))
        self.assertEqual(state.radio_snapshot(), before)
        self.assertEqual(state.waterfall_view_center_snapshot(), 10000)
        self.assertEqual(state.take_carrier_result(), 10000.037)
        self.assertIsNone(state.take_carrier_result())
        self.assertFalse(state.carrier_ready_snapshot())
        self.now += 1
        self.assertIsNone(self.feed(state, 80))
        self.assertFalse(state.spectrum_enabled_snapshot())

    def test_manual_actions_disconnect_and_receiver_switch_cancel_search(self):
        for change in (lambda s:s.set_view(freq_khz=9999),
                       lambda s:s.set_radio_mode('USB'),
                       lambda s:s.set_filter(-1500, 1500),
                       lambda s:s.set_stream_paused(True),
                       lambda s:s.set_server('http://other.test:8073'),
                       lambda s:s.set_external_waterfall(True),
                       lambda s:s.connection_streams.update(waterfall=False)):
            state = self.state()
            self.prepare(state)
            change(state)
            self.assertFalse(state.carrier_ready_snapshot())
            self.assertFalse(state.apply_prepared_carrier())
            self.assertIsNone(self.feed(state, 80))
            self.assertIsNone(state.take_carrier_result())

    def test_no_live_stream_never_tunes(self):
        state = self.state()
        state.connection_streams['waterfall'] = False
        self.assertFalse(state.apply_prepared_carrier())
        self.assertEqual(state.carrier_status_snapshot(), '')
        self.assertEqual(state.snapshot()[1], 10000)

    def test_openwebrx_compatibility_endpoints_do_not_offer_kiwi_capture(self):
        state = self.state()
        with patch.object(ui.owrx, 'is_openwebrx_endpoint', return_value=True):
            self.assertFalse(ui.carrier_button_visible(state))
            self.assertFalse(state.apply_prepared_carrier())

    def test_frequency_changes_and_held_gestures_restart_idle_timer(self):
        state = self.state()
        self.begin_idle(state)
        state.set_view(freq_khz=10001)
        self.feed(state, 3)
        self.assertFalse(state.carrier_search.active)
        self.now += .2
        state.note_carrier_activity()
        self.feed(state, 4)
        self.now += .29
        self.feed(state, 5)
        self.assertFalse(state.carrier_search.active)
        self.now += .02
        self.feed(state, 6)
        self.assertTrue(state.carrier_search.active)
        self.assertEqual(state.carrier_search.target_hz, 10001000)

    def test_first_result_is_ready_while_refining_without_retuning(self):
        state = self.state()
        self.begin_idle(state)
        for seq in range(3, 7):
            self.now += .04
            self.feed(state, seq)
        self.assertTrue(state.carrier_ready_snapshot())
        self.assertTrue(state.carrier_search.active)
        self.assertEqual(state.snapshot()[1], 10000)
        # The time budget ends refinement even if no more rows arrive.
        self.now += 2.1
        self.assertTrue(state.carrier_ready_snapshot())
        self.assertFalse(state.carrier_search.active)
        self.assertTrue(state.apply_prepared_carrier())
        self.assertAlmostEqual(state.snapshot()[1], 10000.037, places=3)

    def test_tune_applies_the_displayed_frequency_only_when_the_carrier_is_current(self):
        state = self.state()
        self.prepare(state)
        shown, approximate = state.carrier_candidate_snapshot()
        self.assertFalse(approximate)
        self.assertEqual(shown, 10000.037)
        state.carrier_search.result_hz += 500
        self.assertFalse(state.apply_prepared_carrier(shown))
        self.assertEqual(state.snapshot()[1], 10000)
        state.carrier_search.result_hz = 10000039
        self.assertTrue(state.apply_prepared_carrier(shown))
        self.assertEqual(state.snapshot()[1], shown)

    def test_tune_control_displays_the_prepared_target(self):
        with patch.object(ui, "draw_styled_two_line_button") as button:
            ui.draw_carrier_waterfall_button(None, candidate_khz=7104.750)
        self.assertEqual(button.call_args.args[2:4], ("TUNE", "7104.750"))

    def test_tune_control_marks_low_resolution_estimates_as_approximate(self):
        with patch.object(ui, "draw_styled_two_line_button") as button:
            ui.draw_carrier_waterfall_button(None, candidate_khz=7104.7, approximate=True)
        self.assertEqual(button.call_args.args[2:4], ("TUNE", "~7104.7"))

    def test_no_carrier_timeout_stays_hidden_without_repeated_searches(self):
        state = self.state()
        self.begin_idle(state)
        self.now += 10
        self.assertIsNone(self.feed(state, 80, noise=True))
        self.assertFalse(ui.carrier_button_visible(state))
        self.now += 100
        self.assertIsNone(self.feed(state, 81, noise=True))
        self.assertFalse(state.carrier_search.active)

    def test_unresolved_live_frames_and_previous_view_frames_are_skipped(self):
        state = self.state(zoom=5)
        for seq in range(8):
            self.now += .1
            self.feed(state, seq, source_zoom=5)
        self.assertFalse(state.carrier_search.active)
        _server, _freq, _zoom, _level, view, server = state.snapshot()
        state.set_view(zoom=14)
        self.now += .31
        frame = rf_frame(10000, 14, 10000037, 9)
        state.feed_carrier_frame(frame, 30000000, 14, 14, 10000, (server, view))
        self.assertIsNone(state.carrier_idle_context)

    def test_waterfall_worker_publishes_every_carrier_row_without_extra_commands(self):
        for action, zoom in (('retune', 6), ('retune', 8), ('resume', 14)):
            with self.subTest(action=action, zoom=zoom):
                self.now = 100.0
                state = self.state(zoom=zoom)
                state.spectrum_enabled = True
                if action == 'retune':
                    state.set_view(freq_khz=10000.005, waterfall_center_khz=10000)
                else:
                    state.set_stream_paused(True)
                    state.set_stream_paused(False)
                    state.connection_ready(state.snapshot()[5], 'audio')
                stop = threading.Event()
                rows = queue.Queue()
                frames = 26

                def incoming():
                    yield b'MSG badp=0'
                    for index in range(frames):
                        self.assertEqual(rows.qsize(), index)
                        self.now += .05
                        if index == frames - 1:
                            stop.set()
                        yield rf_frame(10000, zoom, 10000437, index)

                messages = incoming()
                ws = Mock(sock=object())
                ws.recv.side_effect = lambda: next(messages)
                args = SimpleNamespace(user='test', wf_row_pixels=1)
                with (patch.object(ui.kiwi.KiwiWebSocket, 'connect', return_value=ws) as connect,
                      patch.object(ui.select, 'select', return_value=([ws.sock], [], [])),
                      patch.object(ui.ReceiverRetry, 'wait', side_effect=lambda *_args, **_kwargs: stop.set()),
                      patch.object(ui, 'persist_live_station_health'),
                      patch.object(state, 'update_spectrum', wraps=state.update_spectrum) as spectrum):
                    ui.waterfall_worker(args, rows, stop, state)
                self.assertEqual(rows.qsize(), frames)
                self.assertEqual(spectrum.call_count, frames)
                self.assertEqual(connect.call_count, 1)
                views = [call.args[0] for call in ws.send_text.call_args_list
                         if call.args[0].startswith('SET zoom=')]
                self.assertEqual(views, [f'SET zoom={zoom} cf=10000.000'])
                self.assertTrue(state.carrier_ready_snapshot())

    def test_tap_before_ready_does_not_start_search(self):
        state = self.state()
        self.assertFalse(state.apply_prepared_carrier())
        self.assertFalse(state.carrier_search.active)
        self.assertEqual(state.snapshot()[1], 10000)

    def test_pending_result_is_discarded_by_manual_tune(self):
        state = self.state()
        state.carrier_tuned_khz = 10000.037
        state.set_view(freq_khz=10010)
        self.assertIsNone(state.take_carrier_result())

    def test_control_is_clear_of_frequency_favorite_pause_and_retry_notice(self):
        ui.configure_output(True)
        box = ui.carrier_waterfall_box()
        self.assertEqual(box[1], ui.favorite_waterfall_box()[3]+10)
        self.assertEqual(ui.stream_waterfall_box()[1],8)
        self.assertEqual(ui.stream_waterfall_box()[2],ui.rf_canvas_width()-6)
        self.assertLessEqual(ui.smart_seek_waterfall_box()[3],190)
        self.assertGreater(box[0], ui.rf_canvas_width()/2)
        self.assertLessEqual(box[2], ui.rf_canvas_width())
        self.assertEqual(box[2]-box[0], box[3]-box[1])
        self.assertGreaterEqual(box[3]-box[1], 58)
        state = self.state()
        self.assertFalse(ui.carrier_button_visible(state))
        self.prepare(state)
        self.assertTrue(ui.carrier_button_visible(state))
        state.set_radio_mode('SAM')
        self.assertFalse(ui.carrier_button_visible(state))
        with patch.object(ui, 'draw_styled_button_frame') as frame:
            ui.draw_carrier_waterfall_button(None, alpha=0)
            frame.assert_not_called()


if __name__ == '__main__':
    unittest.main()
