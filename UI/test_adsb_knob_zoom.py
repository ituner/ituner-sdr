"""Physical zoom stays with the active ADS-B map through its menus."""
from types import SimpleNamespace
import threading
import unittest

from adsb_workspace import ADSBWorkspace
from adsb_coverage_touch import CoverageTouch
from adsb_traffic import MAP_ZOOM_MIN, MAP_ZOOM_MAX


class WorkspaceZoomTests(unittest.TestCase):
    def setUp(self):
        self.w = ADSBWorkspace.__new__(ADSBWorkspace)
        self.w.open = True
        self.w.radio_info = self.w.dongles = None
        self.w.scale = 5.0
        self.w.centered = False
        self.w.navigation = []
        for _, flag in self.w.screen_flags():
            setattr(self.w, flag, False)
        self.w.coverage_view = CoverageTouch.__new__(CoverageTouch)
        self.w.coverage_view.zoom = 1.0
        self.w.coverage_view.window_open = False
        self.w.coverage_view.wake = threading.Event()
        self.w.coverage_view.worker = object()

    def test_map_clicks_match_buttons_and_reverse(self):
        self.assertTrue(self.w.zoom_knob(2))
        self.assertAlmostEqual(self.w.scale, 5 * 1.6 * 1.6)
        self.assertTrue(self.w.centered)
        self.w.zoom_knob(-2)
        self.assertAlmostEqual(self.w.scale, 5)
        self.assertEqual(self.w.coverage_view.zoom, 1)

    def test_map_clamps_large_batches(self):
        self.w.zoom_knob(10000)
        self.assertEqual(self.w.scale, MAP_ZOOM_MAX)
        self.w.zoom_knob(-10000)
        self.assertEqual(self.w.scale, MAP_ZOOM_MIN)

    def test_coverage_clicks_use_existing_action_and_limits(self):
        self.w.coverage_open = True
        self.assertTrue(self.w.zoom_knob(2))
        self.assertEqual(self.w.coverage_view.zoom, 1.5)
        self.assertTrue(self.w.coverage_view.wake.is_set())
        self.w.zoom_knob(100)
        self.assertEqual(self.w.coverage_view.zoom, 4)
        self.w.zoom_knob(-100)
        self.assertEqual(self.w.coverage_view.zoom, .5)
        self.assertEqual(self.w.scale, 5)

    def test_settings_and_options_route_to_map_or_coverage(self):
        self.w.navigate('options')
        self.assertEqual(self.w.zoom_target(), 'map')
        self.assertTrue(self.w.zoom_knob(1))
        self.assertEqual(self.w.scale, 8)
        self.w.navigate('coverage')
        self.w.navigate('settings')
        self.assertEqual(self.w.zoom_target(), 'coverage')
        self.assertTrue(self.w.zoom_knob(1))
        self.assertEqual(self.w.coverage_view.zoom, 1.25)
        self.assertEqual(self.w.scale, 8)

    def test_popups_keep_their_underlying_zoom(self):
        self.w.coverage_open = True
        self.w.coverage_view.window_open = True
        self.assertTrue(self.w.zoom_knob(1))
        self.w.coverage_open = False
        self.w.radio_info = SimpleNamespace(open=True)
        self.assertTrue(self.w.zoom_knob(1))
        self.w.radio_info = None
        self.w.dongles = SimpleNamespace(open=True)
        self.assertTrue(self.w.zoom_knob(-1))
        self.assertAlmostEqual(self.w.scale, 5)
        self.assertEqual(self.w.coverage_view.zoom, 1.25)

    def test_traffic_page_has_no_zoom_target(self):
        self.w.navigate('traffic')
        self.assertFalse(self.w.zoom_knob(1))
        self.assertEqual(self.w.scale, 5)

    def test_closed_workspace_ignores_input(self):
        self.w.open = False
        self.assertFalse(self.w.zoom_knob(1))
        self.assertEqual(self.w.scale, 5)


if __name__ == "__main__":
    unittest.main()
