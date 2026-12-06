import unittest
from types import SimpleNamespace
from unittest.mock import patch

from waterfall_history import CompactRow, ReceiverSettings, WaterfallHistory, WaterfallPixels

GRAY = (bytes(range(256)),) * 3


def row(at, width=4, value=42):
    return CompactRow(bytes([value]) * width, GRAY, at)


class HistoryTests(unittest.TestCase):
    def test_live_rows_keep_arriving_while_review_stays_at_selected_time(self):
        import queue
        from waterfall_presenter import WaterfallPresenter

        history = WaterfallHistory(4)
        presenter = WaterfallPresenter()
        pending = queue.Queue()
        for i in range(20):
            history.append(row(i), 7100, 20, i)
        history.scroll(5)
        anchor = history.window(4)
        for frame in range(181):
            now = 20 + frame / 30
            if frame % 6 == 0:
                pending.put(row(now))
            for compact in presenter.take(pending, now, 23, 'receiver'):
                history.append(compact, 7200, 20, now)
            self.assertEqual(history.window(4), anchor)
        self.assertTrue(history.reviewing)
        history.live()
        self.assertFalse(history.reviewing)
        self.assertGreater(history.window(4)[0].compact.captured_at, 25)
        self.assertEqual(history.window(4)[0].center_khz, 7200)

    def test_entering_review_freezes_latest_row_even_without_a_seek(self):
        history = WaterfallHistory(4)
        self.assertFalse(history.begin_review())
        history.append(row(1), 7100, 20, 1)
        self.assertTrue(history.begin_review())
        history.append(row(10), 7100, 20, 10)
        self.assertEqual(history.timestamp(), 1)
        self.assertTrue(history.begin_review())
        self.assertEqual(history.timestamp(), 1)
        history.live()
        self.assertEqual(history.timestamp(), 10)

    def test_five_minutes_and_memory_are_bounded_at_high_input_rates(self):
        history = WaterfallHistory(4)
        for i in range(36001):
            now = i / 100
            history.append(row(now), 7100, 20, now)
        rows = history.window(20000)
        self.assertGreater(len(rows), 8900)
        self.assertLessEqual(len(rows), 9001)
        self.assertGreaterEqual(rows[-1].compact.captured_at, 60)
        self.assertEqual(sum(len(r.compact.pixels) for r in rows), len(rows) * 4)

    def test_review_anchor_does_not_follow_new_rows(self):
        history = WaterfallHistory(4)
        for i in range(20):
            history.append(row(i, value=i), 7100 + i, 20, i)
        history.scroll(5)
        before = history.window(4)
        for i in range(20, 25):
            history.append(row(i), 9000, 40, i)
        self.assertEqual(history.window(4), before)
        self.assertEqual([r.center_khz for r in before], [7114, 7113, 7112, 7111])
        history.live()
        self.assertFalse(history.reviewing)
        self.assertEqual(history.window(4)[0].center_khz, 9000)

    def test_timestamp_seek_can_reach_oldest_row_and_play_forward(self):
        history = WaterfallHistory(4)
        for i in range(20):
            history.append(row(i), 7100, 40, i)
        history.seek(0)
        self.assertEqual(history.timestamp(), 0)
        self.assertEqual(len(history.window(10)), 1)
        history.zoom_review(2)
        self.assertEqual(history.seek(4.5), 4.5)
        self.assertEqual(history.timestamp(), 4)
        self.assertEqual(history.review_view, (7100, 20))
        self.assertEqual(history.seek(30), 19)
        self.assertEqual(history.timestamp(), 19)
        self.assertTrue(history.reviewing)

    def test_expiry_clamps_oldest_view_even_without_new_data(self):
        history = WaterfallHistory(4, seconds=10)
        for i in range(11):
            history.append(row(i), 7100, 20, i)
        history.scroll(1000)
        history.expire(15)
        self.assertEqual([r.compact.captured_at for r in history.window(4)], [5])
        history.expire(21)
        self.assertFalse(history.reviewing)
        self.assertEqual(history.window(4), ())
        self.assertTrue(all(r is None for r in history.rows))

    def test_scroll_clamps_to_both_ends_and_latest_stays_in_history(self):
        history = WaterfallHistory(4)
        for i in range(10):
            history.append(row(i), 7100, 20, i)
        history.scroll(50)
        self.assertEqual(history.top(), 0)
        history.scroll(-500)
        self.assertTrue(history.reviewing)
        self.assertEqual(history.top(), 9)
        history.scroll(1)
        self.assertEqual(history.top(), 8)

    def test_zoom_keeps_time_anchor_until_explicit_return_to_live(self):
        history = WaterfallHistory(4)
        for i in range(20):
            history.append(row(i), 7100, 40, i)
        self.assertIsNone(history.zoom_review(2))
        history.scroll(5)
        before = history.window(4)
        self.assertEqual(history.zoom_review(2), 20)
        self.assertEqual(history.review_view, (7100, 20))
        self.assertEqual(history.zoom_review(.01), 40)
        self.assertEqual(history.review_view, (7100, 40))
        self.assertEqual(history.zoom_review(1000), 40 / 64)
        self.assertEqual(history.window(4), before)
        history.scroll(1)
        self.assertEqual(history.review_view, (7100, 40 / 64))
        history.live()
        self.assertIsNone(history.review_view)

    def test_ruler_follows_recorded_rows_across_a_retune_at_the_same_magnification(self):
        history = WaterfallHistory(4)
        history.append(row(1), 7100, 20, 1)
        history.append(row(2), 9500, 200, 2)
        history.begin_review()
        self.assertEqual(history.review_view, (9500, 200))
        self.assertEqual(history.zoom_review(2), 100)
        history.scroll(1)
        self.assertEqual(history.review_view, (7100, 10))
        history.seek(2)
        self.assertEqual(history.review_view, (9500, 100))

    def test_replay_follows_the_displayed_tune_and_zoom_between_receiver_rows(self):
        history = WaterfallHistory(4)
        history.append(row(1), 7100, 100, 1.25)
        history.record_view(1.25, 7100, 100)
        history.record_view(1.30, 7101, 95)
        history.record_view(1.35, 7102, 90)
        history.append(row(1.20), 7105, 100, 1.40)
        history.record_view(1.40, 7105, 80)
        history.record_view(1.45, 7107, 80)
        history.seek(1.29)
        self.assertEqual(history.timestamp(), 1.25)
        self.assertEqual(history.review_view, (7100, 100))
        history.seek(1.34)
        self.assertEqual(history.timestamp(), 1.25)
        self.assertEqual(history.review_view, (7101, 95))
        history.seek(1.37)
        self.assertEqual(history.review_view, (7102, 90))
        self.assertEqual(history.zoom_review(2), 45)
        history.seek(1.45)
        self.assertEqual(history.timestamp(), 1.40)
        self.assertEqual(history.review_view, (7107, 40))

    def test_unchanged_display_view_survives_row_expiry_without_duplicate_samples(self):
        history = WaterfallHistory(4, seconds=10)
        for now in range(21):
            history.append(row(now), 7000, 100, now)
            history.record_view(now, 7050, 95)
        history.seek(12)
        self.assertEqual(len(history.views), 1)
        self.assertEqual(history.review_view, (7050, 95))
        history.clear()
        self.assertFalse(history.views)

    def test_mode_and_passband_follow_scrubbing_in_both_directions_between_rows(self):
        history = WaterfallHistory(4)
        history.append(row(1), 7100, 100, 1)
        history.append(row(2), 7100, 100, 2)
        am = ReceiverSettings("AM", (-4900, 4900))
        lsb = ReceiverSettings("LSB", (-2700, -300))
        narrow_lsb = ReceiverSettings("LSB", (-1800, -300))
        usb = ReceiverSettings("USB", (300, 2700))
        fm = ReceiverSettings("NBFM", (-6000, 6000))
        changes = ((1.1, am), (1.2, lsb), (1.3, narrow_lsb), (1.4, usb), (1.5, fm))
        for timestamp, settings in changes:
            history.record_settings(timestamp, settings)
            history.record_settings(timestamp + .01, settings)
        self.assertEqual(len(history.settings), len(changes))
        history.seek(1.05)
        self.assertIsNone(history.review_settings)
        for timestamp, settings in (*changes, *reversed(changes)):
            history.seek(timestamp + .02)
            self.assertEqual(history.timestamp(), 1)
            self.assertEqual(history.review_settings, settings)
        history.live()
        self.assertIsNone(history.review_settings)

    def test_mode_at_the_start_of_the_rolling_window_survives_expiry(self):
        history = WaterfallHistory(4, seconds=10)
        am = ReceiverSettings("AM", (-4900, 4900))
        usb = ReceiverSettings("USB", (300, 2700))
        for second in range(21):
            history.append(row(second), 7100, 100, second)
            history.record_settings(second, am if second < 15 else usb)
        history.seek(10)
        self.assertEqual(history.review_settings, am)
        history.seek(16)
        self.assertEqual(history.review_settings, usb)
        history.clear()
        self.assertFalse(history.settings)
        self.assertIsNone(history.review_settings)

    def test_duplicate_display_rows_and_late_packets_are_not_retained_twice(self):
        history = WaterfallHistory(4)
        self.assertTrue(history.append(row(1), 7100, 20, 1))
        self.assertFalse(history.append(row(1), 7100, 20, 1))
        self.assertFalse(history.append(row(.5), 7100, 20, 1))
        self.assertFalse(history.append(row(2, width=5), 7100, 20, 2))
        self.assertFalse(history.append(row(2), 7100, 20, 400))

    def test_rgba_roundtrip_preserves_palette_and_alpha(self):
        palette = (bytes(range(256)), bytes(reversed(range(256))), bytes([123]) * 256)
        compact = CompactRow(bytes([0, 128, 255]), palette, 0)
        self.assertEqual(compact.rgba(), bytes([0, 255, 123, 255, 128, 127, 123, 255, 255, 0, 123, 255]))
        wrapped = WaterfallPixels(compact.rgba(), compact)
        self.assertIsInstance(wrapped, bytes)
        self.assertIs(wrapped.compact, compact)

    def test_clear_releases_history_and_anchor(self):
        history = WaterfallHistory(4)
        for i in range(10):
            history.append(row(i), 7100, 20, i)
        history.scroll(3)
        history.clear()
        self.assertEqual(history.window(4), ())
        self.assertFalse(history.reviewing)
        self.assertEqual(history.next, 0)


class HistoryDisplayTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import kiwi_gl_display as ui
        cls.ui = ui

    def test_actions_remain_drawable_but_are_inert_while_reviewing(self):
        ui = self.ui
        state = SimpleNamespace(smart_seek_available=lambda: True)
        with patch.object(ui, 'carrier_button_visible', return_value=True):
            for action in ('TUNE', 'SCAN'):
                self.assertTrue(ui.waterfall_action_enabled(state, action))
                self.assertFalse(ui.waterfall_action_enabled(state, action, reviewing=True))
        with patch.object(ui, 'draw_styled_two_line_button') as disabled, \
                patch.object(ui, 'draw_styled_text_button') as enabled:
            for action, box in (('TUNE', ui.carrier_waterfall_box()), ('SCAN', ui.smart_seek_waterfall_box())):
                ui.draw_waterfall_text_button(None, box, action, enabled=False)
                self.assertEqual(disabled.call_args.args[1:3], (box, action))
                self.assertFalse(disabled.call_args.kwargs['enabled'])
            enabled.assert_not_called()

    def test_live_notice_reuses_zoom_panel_and_notice_color(self):
        ui = self.ui
        with patch.object(ui, 'draw_green_osd_panel') as panel, patch.object(ui, 'draw_text') as text:
            ui.draw_waterfall_live_osd(None, 180)
            panel.assert_called_once_with(ui.ZOOM_OSD_BOX, 180)
            self.assertEqual(text.call_args.args[3], 'LIVE ENABLED')
            self.assertEqual(text.call_args.args[4], ui.APP_UI_STYLE.palette.notice)
            panel.reset_mock()
            ui.draw_waterfall_live_osd(None, 0)
            panel.assert_not_called()

    def test_source_pixels_roundtrip_for_all_display_palettes(self):
        ui = self.ui
        for palette in ('classic', 'kiwi', 'gqrx'):
            image = ui.kiwi.waterfall_line(bytes(range(256)), ui.waterfall_mapper(palette),
                                         31, 210, width=1024, retain_compact=True)
            compact = image.info['waterfall_compact']
            self.assertEqual(compact.rgba(), image.convert('RGBA').tobytes())
            self.assertEqual(len(compact.pixels), 1024)

    def test_gesture_directions_do_not_overlap_or_accept_jitter(self):
        ui = self.ui
        args = SimpleNamespace(swipe_start_px=12)
        for x, y, vertical, horizontal in ((2, -60, True, False), (60, 2, False, True),
                                          (4, 3, False, False), (40, 40, False, False)):
            self.assertEqual(ui.is_waterfall_history_drag(0, 0, x, y, args), vertical)
            self.assertEqual(ui.is_deliberate_waterfall_drag(0, 0, x, y, args), horizontal)

    def test_spectrum_aligns_with_shifted_history_ruler(self):
        zoom = self.ui.zoomed_spectrum_values
        values = (0, 1, 2, 3, 4)
        self.assertEqual(zoom(values, 40, 20, 10), (2, 2.5, 3, 3.5, 4))
        self.assertEqual(zoom(values, 40, 80, 0), (0, 0, 2, 4, 0))
        self.assertIs(zoom(values, 40, 80), values)

    def test_live_endpoint_shares_the_timeline_and_uses_its_release_point(self):
        ui = self.ui
        ui.configure_output(True)
        slider = ui.waterfall_timeline_box()
        live = ui.waterfall_timeline_live_box(slider)
        x, y = (live[0] + live[2]) / 2, (live[1] + live[3]) / 2
        self.assertGreaterEqual(live[3] - live[1], 56)
        self.assertIsNone(ui.waterfall_history_action_at(x, slider[1] + 10, slider))
        self.assertIsNone(ui.waterfall_history_action_at(x, y, None))
        self.assertIsNone(ui.waterfall_history_action_at(x, y, slider, modal_open=True))
        self.assertEqual(ui.waterfall_history_action_at(x, y, slider), "waterfall_history_seek")
        self.assertTrue(ui.waterfall_timeline_released_at_live(x, y, slider))
        self.assertTrue(ui.waterfall_timeline_released_at_live(x, slider[1] + 10, slider))
        self.assertFalse(ui.waterfall_timeline_released_at_live(x, live[3] + 1, slider))
        self.assertFalse(ui.waterfall_timeline_released_at_live(live[0] - 1, y, slider))
        self.assertIn("waterfall_history_seek", ui.VALUE_SLIDER_GESTURES)

    def test_live_face_has_clearance_from_the_readout_and_the_newest_thumb(self):
        ui = self.ui
        slider = ui.waterfall_timeline_box()
        face = ui.waterfall_timeline_live_face(slider)
        self.assertGreaterEqual(face[1] - (slider[1] + 51), 12)
        self.assertGreaterEqual(ui.waterfall_timeline_thumb_box(slider, 0, 300)[1] - face[3], 8)
        with patch.object(ui, "draw_text") as text, patch.object(ui, "draw_logical_rounded_rect") as panels, \
                patch.object(ui, "draw_logical_line"), patch.object(ui, "draw_logical_circle") as circles:
            history = WaterfallHistory(4)
            ui.draw_waterfall_history_review(None, history, 0, slider, False)
        live_label = next(entry for entry in text.call_args_list if entry.args[3] == "LIVE")
        history_label = next(entry for entry in text.call_args_list if entry.args[3] == "HISTORY")
        center_y = (face[1] + face[3]) / 2
        self.assertEqual(live_label.args[2], center_y)
        self.assertEqual(live_label.args[5], history_label.args[5])
        self.assertEqual(live_label.kwargs["family"], ui.APP_UI_STYLE.button.font_family)
        self.assertTrue(all(entry.args[1] == center_y for entry in circles.call_args_list))
        self.assertEqual(panels.call_args_list[1].args[4], ui.APP_UI_STYLE.button.radius)
        thumb_fill = panels.call_args_list[-1].args[5]
        self.assertLess(sum(thumb_fill[:3]), sum(ui.APP_UI_STYLE.palette.slider_thumb[:3]))

    def test_tapping_live_opens_history_in_both_waterfall_widths(self):
        ui = self.ui
        ui.configure_output(True)
        self.addCleanup(ui.set_home_rail_hidden, False)
        for expanded in (False, True):
            ui.set_home_rail_hidden(expanded)
            left, top, right, bottom = ui.waterfall_live_entry_box()
            x, y = (left + right) / 2, (top + bottom) / 2
            self.assertGreaterEqual(min(right - left, bottom - top), 56)
            self.assertLess(right, ui.carrier_waterfall_box()[0])
            self.assertIsNone(ui.waterfall_history_action_at(x, y, None))
            self.assertIsNone(ui.waterfall_history_action_at(x, y, None, live_entry_enabled=True, modal_open=True))
            self.assertEqual(ui.waterfall_history_action_at(x, y, None, live_entry_enabled=True),
                             "waterfall_history_open")
            self.assertNotEqual(ui.waterfall_history_action_at(
                x, y, ui.waterfall_timeline_box(), live_entry_enabled=True), "waterfall_history_open")

    def test_timeline_is_one_touch_target_across_its_time_range(self):
        ui = self.ui
        slider = ui.waterfall_timeline_box()
        self.assertGreaterEqual(slider[3] - slider[1], ui.LOGICAL_H * .6)
        newest, oldest = ui.waterfall_timeline_track(slider)
        x = (slider[0] + slider[2]) / 2
        for y in (newest, (newest + oldest) / 2, oldest):
            self.assertEqual(ui.waterfall_history_action_at(x, y, slider), "waterfall_history_seek")
            self.assertIsNone(ui.waterfall_history_action_at(x, y, None))
            self.assertIsNone(ui.waterfall_history_action_at(x, y, slider, modal_open=True))
        self.assertEqual(ui.waterfall_timeline_age(oldest, slider, 300), 300)
        self.assertEqual(ui.waterfall_timeline_age(newest, slider, 300), 0)
        self.assertEqual(ui.waterfall_timeline_age((newest + oldest) / 2, slider, 300), 150)

    def test_replay_thumb_moves_toward_live_on_the_fixed_timeline(self):
        ui = self.ui
        ui.configure_output(True)
        self.addCleanup(ui.set_home_rail_hidden, False)
        history = WaterfallHistory(4)
        for captured_at in (0, 30, 60, 90, 120, 130):
            history.append(row(captured_at), 7100, 40, captured_at)
        history.seek(30)
        for expanded in (False, True):
            ui.set_home_rail_hidden(expanded)
            slider = ui.waterfall_timeline_box()
            newest, oldest = ui.waterfall_timeline_track(slider)
            self.assertEqual(slider[3] - oldest, 28)
            self.assertEqual(ui.LOGICAL_H - ui.BOTTOM_STATUS_H - ui.BOTTOM_RULER_H - slider[3], 48)
            with patch.object(ui, "draw_text") as text, \
                    patch.object(ui, "draw_logical_rounded_rect") as panels, \
                    patch.object(ui, "draw_logical_line"), patch.object(ui, "draw_logical_circle"):
                ui.draw_waterfall_history_review(None, history, 120, slider, True, position=30)
                first_y = panels.call_args.args[1]
                ui.draw_waterfall_history_review(None, history, 120, slider, True, position=31)
                second_y = panels.call_args.args[1]
            self.assertAlmostEqual(first_y - second_y, (oldest - newest) / history.seconds)
            ages = [call.args[3] for call in text.call_args_list if call.args[3].endswith(" AGO")]
            self.assertEqual(ages, ["1:30 AGO", "1:29 AGO"])

    def test_wide_timeline_grabs_thumb_without_jumping_the_playhead(self):
        ui = self.ui
        ui.configure_output(True)
        self.addCleanup(ui.set_home_rail_hidden, False)
        for expanded in (False, True):
            ui.set_home_rail_hidden(expanded)
            slider = ui.waterfall_timeline_box()
            caret = ui.home_rail_restore_box() if expanded else ui.home_rail_collapse_box()
            self.assertGreaterEqual(slider[2] - slider[0], 160)
            if caret[0] >= slider[0]:
                self.assertLess(slider[2], caret[0])
            live = ui.waterfall_timeline_live_box(slider)
            self.assertGreaterEqual(live[3] - live[1], 64)
            thumb = ui.waterfall_timeline_thumb_box(slider, 120, 300)
            self.assertGreaterEqual(thumb[2] - thumb[0], 56)
            self.assertEqual(thumb[3] - thumb[1], 30)
            x = (thumb[0] + thumb[2]) / 2
            y = (thumb[1] + thumb[3]) / 2 + 16
            offset = ui.waterfall_timeline_grab_offset(x, y, slider, 120, 300)
            self.assertAlmostEqual(offset, 16)
            self.assertAlmostEqual(ui.waterfall_timeline_grab_offset(x, y + 11, slider, 120, 300), 27)
            self.assertAlmostEqual(ui.waterfall_timeline_age(y - offset, slider, 300), 120)
            self.assertIsNone(ui.waterfall_timeline_grab_offset(slider[2] - 8, y, slider, 120, 300))
            self.assertIsNone(ui.waterfall_timeline_grab_offset(x, live[3] - 3, slider, 0, 300))
            self.assertEqual(ui.waterfall_timeline_grab_offset(x, live[3] + 6, slider, 0, 300), -16)

    def test_playback_pans_with_the_recorded_view_without_uploading_the_same_rows(self):
        ui = self.ui
        with patch.object(ui, 'GL') as gl, patch.object(ui, 'WF_TEX_W', 4), \
                patch.object(ui, 'WF_TEX_H', 4), patch.object(ui, 'draw_logical_rect'), \
                patch.object(ui.WaterfallTexture, '_draw_frequency_aligned') as align:
            texture = ui.WaterfallTexture(retain_history=True)
            for captured, displayed in ((1, 1.25), (1.2, 1.4)):
                pixels = row(captured)
                texture.push_line(WaterfallPixels(pixels.rgba(), pixels), 7100, 100, presented_at=displayed)
            texture.history.record_view(1.25, 7100, 100)
            texture.history.record_view(1.30, 7101, 95)
            texture.history.seek(1.26)
            texture.draw(0, 0, 4, 4, 8000, 100)
            align.assert_called_with(0, 0, 4, 4, 7100, 100, 0)
            gl.glTexSubImage2D.reset_mock()
            texture.history.seek(1.31)
            texture.draw(0, 0, 4, 4, 8000, 100)
            align.assert_called_with(0, 0, 4, 4, 7101, 95, 0)
            gl.glTexSubImage2D.assert_not_called()

    def test_anchored_view_uploads_only_after_scroll_or_theme_change(self):
        ui = self.ui
        with patch.object(ui, 'GL') as gl, patch.object(ui, 'WF_TEX_W', 4), \
                patch.object(ui, 'WF_TEX_H', 4), patch.object(ui, 'time') as clock, \
                patch.object(ui, 'draw_logical_rect'), \
                patch.object(ui.WaterfallTexture, '_draw_frequency_aligned') as align:
            clock.monotonic.return_value = 20
            texture = ui.WaterfallTexture(retain_history=True)
            for i in range(20):
                compact = row(i)
                texture.push_line(WaterfallPixels(compact.rgba(), compact), 7100, 20)
            texture.history.scroll(5)
            gl.glTexSubImage2D.reset_mock()
            texture.draw(0, 0, 4, 4, 7100, 20)
            self.assertEqual(gl.glTexSubImage2D.call_count, 1)
            texture.history.zoom_review(2)
            texture.draw(0, 0, 4, 4, 7300, 40)
            align.assert_called_with(0, 0, 4, 4, 7100, 10, 0)
            self.assertEqual(gl.glTexSubImage2D.call_count, 1)
            texture.draw(0, 0, 4, 4, 7100, 20)
            self.assertEqual(gl.glTexSubImage2D.call_count, 1)
            compact = row(20)
            texture.push_line(WaterfallPixels(compact.rgba(), compact), 7100, 20)
            gl.glTexSubImage2D.reset_mock()
            texture.draw(0, 0, 4, 4, 7100, 20)
            gl.glTexSubImage2D.assert_not_called()
            texture.history.scroll(1)
            texture.draw(0, 0, 4, 4, 7100, 20)
            gl.glTexSubImage2D.assert_not_called()
            clock.monotonic.return_value += .04
            texture.draw(0, 0, 4, 4, 7100, 20)
            self.assertEqual(gl.glTexSubImage2D.call_count, 1)
            with patch.object(ui, 'waterfall_theme_signature', return_value=('changed',)):
                texture.draw(0, 0, 4, 4, 7100, 20)
            self.assertEqual(gl.glTexSubImage2D.call_count, 2)
            texture.clear()
            self.assertFalse(texture.history.reviewing)
            self.assertIsNone(texture.history_view_key)


if __name__ == '__main__':
    unittest.main()
