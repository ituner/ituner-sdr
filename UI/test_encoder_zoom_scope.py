"""Physical zoom must never retune an invisible HOME waterfall."""
import ast
import copy
from pathlib import Path
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock

import kiwi_gl_display as ui
from encoder_zoom import ContinuousHomeZoom, workspace_zoom_context, zoom_factor, zoom_workspace


class EncoderZoomScopeTests(unittest.TestCase):
    home_menus = {
        'menu_open', 'settings_menu_open', 'digital_menu_open', 'radio_setup_open',
        'audio_panel_open', 'display_setup_open', 'filter_drawer_open', 'receiver_home_panel_open',
        'fan_curve_panel_open', 'frequency_drawer_open', 'compact_font_review_open',
        'network_panel_open', 'tests_panel_open', 'asr_panel_open', 'band_navigation_open',
        'filter_panel_open', 'cpu_utilization_graph_open', 'audio_transport_graph_open',
    }

    @classmethod
    def setUpClass(cls):
        tree = ast.parse(Path(__file__).with_name('kiwi_gl_display.py').read_text())
        cls.nodes = {n.name: n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)}

    def setUp(self):
        names = ('home_screen_blocked', 'home_screen_visible',
                 'encoder_zoom_context', 'encoder_zoom_feedback_visible', 'apply_encoder_zoom',
                 'change_receiver_map_zoom', 'change_history_zoom')
        nodes = [copy.deepcopy(self.nodes[name]) for name in names]
        self.flags = {n.id for n in ast.walk(nodes[0]) if isinstance(n, ast.Name) and n.id.endswith('_open')}
        scope = {name: False for name in self.flags}
        for name in ('theme_editor', 'smeter_picker', 'application_update', 'power_control', 'audio_test_workspace',
                     'station_workspace', 'usb_station_view', 'usb_radios_workspace', 'cw_workspace', 'qrss_workspace',
                     'hell_workspace', 'sstv_workspace', 'seek_view', 'vhf_workspace', 'adsb_workspace', 'microphone_workspace'):
            scope[name] = NS(open=False)
        scope.update(usb_popup=NS(visible=lambda: False), web_apps=NS(blocks_touch=False, publish_encoder_notice=Mock()),
                     LCD_800_MODE=True, LCD_RADIO_DRAWER_PROGRESS=0, picker_open=False, picker_map_open=False,
                     fmdx_shared_prompt_open=False,
                     shared_keyboard_open=lambda: False, wake_controls=Mock(), change_zoom=Mock(), change_home_encoder_zoom=Mock(return_value="HOME  10 kHz"),
                     args=NS(zoom_osd_seconds=1.8), time=NS(monotonic=lambda: 100),
                     state=NS(waterfall_enabled_snapshot=lambda: True, spectrum_snapshot=lambda: (False,)),
                     display_freq=7100, display_span=20, active_waterfall_center=lambda freq, span: freq,
                     format_zoom_span=ui.format_zoom_span,
                     workspace_zoom_context=workspace_zoom_context, zoom_workspace=zoom_workspace,
                     zoom_factor=zoom_factor, clamp=lambda x, a, b: max(a, min(b, x)),
                     RADIOGARDEN_ZOOM_TAP_FACTOR=ui.RADIOGARDEN_ZOOM_TAP_FACTOR,
                     GLOBE_FINE_ZOOM_FACTOR=ui.GLOBE_FINE_ZOOM_FACTOR,
                     receiver_map_zoom_scale=ui.receiver_map_zoom_scale,
                     picker_map_zoom_target=None, picker_map_lock_target=None, picker_map_scale=1, search_open=False,
                     encoder_zoom_osd_context=None, encoder_zoom_osd_until=0, volume_osd_until=105)
        scope['wf_texture'] = NS(history=NS(reviewing=False))
        # Execute the real nested dispatch with a small fake application state.
        class Globals(ast.NodeTransformer):
            def visit_Nonlocal(self, node):
                return ast.copy_location(ast.Global(names=node.names), node)
        module = Globals().visit(ast.Module(body=nodes, type_ignores=[]))
        exec(compile(ast.fix_missing_locations(module), 'encoder-scope', 'exec'), scope)
        self.scope = scope

    def test_home_changes_visible_rf_and_clears_old_volume_feedback(self):
        self.scope['apply_encoder_zoom'](2)
        self.scope['change_home_encoder_zoom'].assert_called_once_with(2)
        self.assertEqual(self.scope['encoder_zoom_osd_title'], 'ZOOM IN')
        self.assertEqual(self.scope['volume_osd_until'], 0)
        self.scope['web_apps'].publish_encoder_notice.assert_not_called()

    def test_v4_mechanical_reader_filters_bounce_and_counts_each_detent(self):
        constructors = [call for call in ast.walk(self.nodes['main'])
                        if isinstance(call, ast.Call) and isinstance(call.func, ast.Name)
                        and call.func.id == 'EncoderReader']
        self.assertEqual(len(constructors), 1)
        self.assertEqual({kw.arg: ast.literal_eval(kw.value) for kw in constructors[0].keywords},
                         {'debounce_us': 200, 'edges_per_step': 2})

    def test_home_handler_crops_every_detent_and_only_changes_integer_source_at_boundary(self):
        node = copy.deepcopy(self.nodes['change_home_encoder_zoom'])
        for index, statement in enumerate(node.body):
            if isinstance(statement, ast.Nonlocal):
                node.body[index] = ast.copy_location(ast.Global(names=statement.names), statement)
        current = [7]
        state = NS(snapshot=lambda: ('rx', 7100, current[0], -80, 1, 3),
                   receiver_type_snapshot=lambda: 'kiwi', external_waterfall_snapshot=lambda: False)
        state.set_view = Mock(side_effect=lambda zoom: current.__setitem__(0, zoom))
        span_at = ContinuousHomeZoomTests.span_at
        native = span_at(7)
        scope = dict(state=state, rtl_lab=NS(is_running=lambda: False),
                     continuous_home_zoom=ContinuousHomeZoom(), display_span=native,
                     args=NS(max_zoom=16), receiver_display_span=lambda level, _kind: span_at(level),
                     remember_current_view=Mock(), animate_to=Mock())
        exec(compile(ast.fix_missing_locations(ast.Module(body=[node], type_ignores=[])), 'home-zoom', 'exec'), scope)
        detail = scope['change_home_encoder_zoom'](1)
        self.assertIn('10% STEP', detail)
        state.set_view.assert_not_called()
        self.assertAlmostEqual(scope['animate_to'].call_args.args[1], native / 1.10)
        scope['change_home_encoder_zoom'](-1)
        state.set_view.assert_not_called()
        scope['change_home_encoder_zoom'](-1)
        state.set_view.assert_called_once_with(zoom=6)
        self.assertAlmostEqual(scope['animate_to'].call_args.args[1], native * 1.10)

    def test_home_menus_pass_zoom_to_the_waterfall(self):
        for flag in sorted(self.home_menus):
            with self.subTest(flag=flag):
                self.scope[flag] = True
                self.scope['apply_encoder_zoom'](1)
                self.scope['change_home_encoder_zoom'].assert_called_once_with(1)
                self.scope['change_home_encoder_zoom'].reset_mock()
                self.assertEqual(self.scope['encoder_zoom_osd_context'], ('home',))
                self.assertTrue(self.scope['encoder_zoom_feedback_visible']())
                self.assertFalse(self.scope['home_screen_visible']())
                self.scope[flag] = False
        self.scope['web_apps'].publish_encoder_notice.assert_not_called()

    def test_exclusive_screens_ignore_zoom_silently(self):
        for flag in sorted(self.flags - self.home_menus):
            with self.subTest(flag=flag):
                self.scope[flag] = True
                self.scope['apply_encoder_zoom'](1)
                self.scope['change_zoom'].assert_not_called()
                self.scope['change_home_encoder_zoom'].assert_not_called()
                self.assertFalse(self.scope['home_screen_visible']())
                self.assertEqual(self.scope['encoder_zoom_osd_until'], 0)
                self.scope[flag] = False
        self.scope['web_apps'].publish_encoder_notice.assert_not_called()

    def test_mode_drawer_animation_and_theme_menu_keep_underlying_zoom(self):
        self.scope['LCD_RADIO_DRAWER_PROGRESS'] = .5
        self.scope['theme_editor'].open = True
        self.scope['apply_encoder_zoom'](-1)
        self.scope['change_home_encoder_zoom'].assert_called_once_with(-1)
        self.assertTrue(self.scope['encoder_zoom_feedback_visible']())

    def test_keyboard_external_browser_and_usb_notice_block_hidden_maps(self):
        self.scope.update(picker_open=True, picker_map_open=True)
        for target, attr in ((self.scope['power_control'], 'open'), (self.scope['web_apps'], 'blocks_touch')):
            setattr(target, attr, True)
            self.scope['apply_encoder_zoom'](1)
            self.assertIsNone(self.scope['picker_map_zoom_target'])
            self.scope['change_zoom'].assert_not_called()
            setattr(target, attr, False)
        self.scope['shared_keyboard_open'] = lambda: True
        self.scope['apply_encoder_zoom'](1)
        self.assertIsNone(self.scope['picker_map_zoom_target'])
        self.scope['shared_keyboard_open'] = lambda: False
        self.scope['usb_popup'].visible = lambda: True
        self.scope['apply_encoder_zoom'](1)
        self.assertIsNone(self.scope['picker_map_zoom_target'])
        self.scope['web_apps'].publish_encoder_notice.assert_not_called()

    def test_receiver_globe_zoom_accumulates_without_changing_rf(self):
        self.scope.update(picker_open=True, picker_map_open=True, audio_panel_open=True)
        self.scope['apply_encoder_zoom'](2)
        self.scope['apply_encoder_zoom'](1)
        self.assertAlmostEqual(self.scope['picker_map_zoom_target'], ui.GLOBE_FINE_ZOOM_FACTOR ** 3)
        self.assertEqual(self.scope['encoder_zoom_osd_title'], 'ZOOM IN')
        self.assertIn('GLOBE', self.scope['encoder_zoom_osd_detail'])
        self.scope['change_zoom'].assert_not_called()
        self.assertFalse(self.scope['home_screen_visible']())

    def test_globe_knob_takes_over_auto_focus_and_clamps_large_batches(self):
        self.scope.update(picker_open=True, picker_map_open=True,
                          picker_map_lock_target=(1, 1), picker_map_zoom_target=150.0)
        zoom = self.scope['apply_encoder_zoom']
        zoom(1)
        self.assertIsNone(self.scope['picker_map_lock_target'])
        self.assertAlmostEqual(self.scope['picker_map_zoom_target'], ui.GLOBE_FINE_ZOOM_FACTOR)
        zoom(10000)
        self.assertEqual(self.scope['picker_map_zoom_target'], ui.RADIOGARDEN_ZOOM_MAX)
        zoom(-10000)
        self.assertEqual(self.scope['picker_map_zoom_target'], ui.RADIOGARDEN_ZOOM_MIN)

    def test_receiver_list_and_unavailable_rf_do_not_change_hidden_waterfall(self):
        self.scope['picker_open'] = True
        self.scope['apply_encoder_zoom'](1)
        self.scope['picker_open'] = False
        self.scope['state'].waterfall_enabled_snapshot = lambda: False
        self.scope['apply_encoder_zoom'](1)
        self.scope['change_zoom'].assert_not_called()
        self.scope['web_apps'].publish_encoder_notice.assert_not_called()
        self.scope['change_home_encoder_zoom'].assert_not_called()
        self.scope['wake_controls'].assert_not_called()

    def test_history_zoom_does_not_change_the_live_receiver(self):
        self.scope['wf_texture'].history.reviewing = True
        self.scope['wf_texture'].history.zoom_review = Mock(return_value=20 / 1.10)
        self.scope['audio_panel_open'] = True
        self.scope['apply_encoder_zoom'](1)
        self.scope['wf_texture'].history.zoom_review.assert_called_once_with(7100, 20, 1.10, 100)
        self.assertEqual(self.scope['encoder_zoom_osd_detail'], 'WATERFALL HISTORY  18.2 kHz')
        self.assertEqual(self.scope['encoder_zoom_osd_context'], ('history',))
        self.assertTrue(self.scope['encoder_zoom_feedback_visible']())
        self.scope['wf_texture'].history.reviewing = False
        self.assertFalse(self.scope['encoder_zoom_feedback_visible']())
        self.scope['change_zoom'].assert_not_called()
        self.scope['web_apps'].publish_encoder_notice.assert_not_called()
        self.scope['change_home_encoder_zoom'].assert_not_called()

    def test_adsb_feedback_expires_on_page_change(self):
        workspace = NS(open=True, zoom_target=lambda: 'map', scale=2,
                       zoom_knob=Mock(return_value=True))
        self.scope['adsb_workspace'] = workspace
        self.scope['apply_encoder_zoom'](-1)
        workspace.zoom_knob.assert_called_once_with(-1)
        self.scope['change_zoom'].assert_not_called()
        self.assertTrue(self.scope['encoder_zoom_feedback_visible']())
        workspace.zoom_target = lambda: None
        self.assertFalse(self.scope['encoder_zoom_feedback_visible']())
        workspace.zoom_knob.return_value = False
        self.scope['apply_encoder_zoom'](1)
        self.assertEqual(workspace.zoom_knob.call_count, 1)
        self.scope['change_zoom'].assert_not_called()
        self.scope['web_apps'].publish_encoder_notice.assert_not_called()


class WorkspaceZoomTests(unittest.TestCase):
    def test_adsb_feedback_uses_existing_workspace_zoom(self):
        workspace = NS(zoom_target=lambda: 'coverage', coverage_view=NS(zoom=1.5),
                       zoom_knob=Mock(return_value=True))
        self.assertEqual(zoom_workspace(workspace, 'adsb', 2), 'COVERAGE  150.0%')
        workspace.zoom_knob.assert_called_once_with(2)
        workspace.zoom_knob.return_value = False
        self.assertIsNone(zoom_workspace(workspace, 'adsb', 1))

    def test_vhf_zoom_uses_map_under_settings_but_skips_data_or_entry(self):
        workspace = NS(dongles=NS(open=False), mode='ais', view='map', overlay=None,
                       map=NS(zoom=Mock(), scale=5))
        self.assertIn('AIS MAP', zoom_workspace(workspace, 'vhf', 1))
        workspace.map.zoom.assert_called_once_with(1.10)
        workspace.overlay = 'profiles'
        self.assertIn('AIS MAP', zoom_workspace(workspace, 'vhf', 1))
        for field, value in (('view', 'data'), ('overlay', 'number')):
            before = getattr(workspace, field)
            setattr(workspace, field, value)
            self.assertIsNone(zoom_workspace(workspace, 'vhf', 1))
            setattr(workspace, field, before)
        self.assertEqual(workspace.map.zoom.call_count, 2)

    def test_spectrum_only_zoomable_charts_accept_zoom(self):
        spectrum = NS(overlay=None, screen='survey', view=(1e6, 2e6), state={'settings': {'low': 1e6}}, zoom=Mock())
        workspace = NS(dongles=NS(open=False), mode='spectrum', spectrum=spectrum)
        self.assertIn('SPECTRUM', zoom_workspace(workspace, 'vhf', 2))
        spectrum.zoom.assert_called_once_with(1 / 1.10 ** 2)
        spectrum.overlay = 'settings'
        self.assertIn('SPECTRUM', zoom_workspace(workspace, 'vhf', 1))
        for screen in ('signals', 'watch', 'tools', 'reports'):
            spectrum.screen = screen
            self.assertIsNone(zoom_workspace(workspace, 'vhf', 1))
        spectrum.screen = 'survey'
        spectrum.overlay = 'label'
        self.assertIsNone(zoom_workspace(workspace, 'vhf', 1))
        self.assertEqual(spectrum.zoom.call_count, 2)

    def test_scan_history_zooms_plot_center_but_setup_and_keyboard_do_not(self):
        view = NS(open=True, page='history', keyboard=False, plot_box=lambda: (20, 100, 1200, 650), zoom_at=Mock(), zoom=2)
        self.assertIn('SCAN HISTORY', zoom_workspace(view, 'scan', -2))
        view.zoom_at.assert_called_once_with(1.10 ** -2, 610)
        view.page = 'setup'
        self.assertIsNone(zoom_workspace(view, 'scan', 1))
        view.page = 'history'
        view.keyboard = True
        self.assertIsNone(zoom_workspace(view, 'scan', 1))
        self.assertIsNone(zoom_workspace(None, 'scan', 1))
        self.assertEqual(view.zoom_at.call_count, 1)


class ContinuousHomeZoomTests(unittest.TestCase):
    @staticmethod
    def span_at(level):
        return 30000 / 2 ** level if level <= 14 else (30000 / 2 ** 14) / {15: 4, 16: 8}[level]

    def test_one_detent_is_real_ten_percent_crop_without_server_change(self):
        zoom = ContinuousHomeZoom()
        native = self.span_at(7)
        level, span = zoom.step('kiwi', 7, native, 1, 0, 16, self.span_at)
        self.assertEqual(level, 7)
        self.assertAlmostEqual(span, native / 1.10)
        self.assertAlmostEqual(zoom.span('kiwi', 7, native), native / 1.10)

    def test_zoom_out_crosses_source_level_without_doubling_visible_span(self):
        zoom = ContinuousHomeZoom()
        native = self.span_at(7)
        level, span = zoom.step('kiwi', 7, native, -1, 0, 16, self.span_at)
        self.assertEqual(level, 6)
        self.assertAlmostEqual(span, native * 1.10)
        self.assertLess(span, self.span_at(level))
        level, restored = zoom.step('kiwi', level, span, 1, 0, 16, self.span_at)
        self.assertEqual(level, 7)
        self.assertAlmostEqual(restored, native)

    def test_every_level_boundary_and_digital_gap_remains_covered(self):
        zoom = ContinuousHomeZoom()
        level, span = 0, self.span_at(0)
        for direction in (1, -1):
            for _ in range(1500):
                before = span
                level, span = zoom.step('kiwi', level, span, direction, 0, 16, self.span_at)
                self.assertLessEqual(span, self.span_at(level) + 1e-12)
                expected = max(self.span_at(16), min(self.span_at(0), before / zoom_factor(direction)))
                self.assertAlmostEqual(span, expected)
                self.assertGreaterEqual(span, self.span_at(16))
        self.assertAlmostEqual(span, self.span_at(0))

    def test_source_switch_or_explicit_coarse_level_clears_override(self):
        zoom = ContinuousHomeZoom()
        native = self.span_at(7)
        zoom.step('kiwi-a', 7, native, 3, 0, 16, self.span_at)
        self.assertLess(zoom.span('kiwi-a', 7, native), native)
        self.assertEqual(zoom.span('kiwi-b', 7, native), native)
        zoom.step('kiwi-b', 7, native, 3, 0, 16, self.span_at)
        self.assertEqual(zoom.span('kiwi-b', 8, self.span_at(8)), self.span_at(8))

    def test_repeated_detents_accumulate_from_target_not_animation_frame(self):
        zoom = ContinuousHomeZoom()
        native = self.span_at(7)
        zoom.step('kiwi', 7, native, 1, 0, 16, self.span_at)
        # Before animation reaches its target, the prior target remains authoritative.
        current = zoom.span('kiwi', 7, native)
        _level, span = zoom.step('kiwi', 7, current, 1, 0, 16, self.span_at)
        self.assertAlmostEqual(span, native / 1.10 ** 2)


if __name__ == '__main__':
    unittest.main()
