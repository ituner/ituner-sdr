"""Boundary and scale tests for first-party web control typography."""
import unittest
from pathlib import Path
from web_button_typography import inject_button_typography

PAGE = b'<html><head></head><body><h1>Readout</h1><button>Start</button><iframe src="/map/"></iframe></body></html>'


class WebButtonTypographyTests(unittest.TestCase):
    def test_scale_is_applied_once_and_injection_is_idempotent(self):
        for percent, title, subtitle in ((80, '14.4', '11.2'), (100, '18', '14'), (120, '21.6', '16.8')):
            with self.subTest(percent=percent):
                theme = dict(text_scale_percent=percent, font_style='clean')
                result = inject_button_typography(PAGE, theme=theme)
                self.assertIn(f'font-size:{title}px !important;font-weight:700'.encode(), result)
                self.assertIn(f'font-size:{subtitle}px !important;font-weight:400'.encode(), result)
                self.assertIn(b'"Liberation Sans"', result)
                self.assertEqual(inject_button_typography(result, theme=theme), result)
                self.assertIn(PAGE.split(b'<body>')[1], result)

    def test_unrelated_pages_and_third_party_map_are_untouched(self):
        for path in ('/map/', '/map/index.html', '/external/app', '/spectrum/reports/1/index.html'):
            self.assertEqual(inject_button_typography(PAGE, path, theme={}), PAGE)
        self.assertEqual(inject_button_typography(b'{}', theme={}), b'{}')

    def test_routes_cover_local_screens_and_preview_shell_only(self):
        for path in ('/', '/weather', '/compare', '/spectrum?touch=1', '/settings', '/dongles', '/usb-radios', '/sstv/', '/wspr', '/cw', '/hell', '/qrss', '/search', '/apps/groundstation'):
            with self.subTest(path=path):
                self.assertIn(b'id="ituner-button-typography"', inject_button_typography(PAGE, path, theme={}))

    def test_all_first_party_documents_receive_styles(self):
        root = Path(__file__).parent
        for name in ('adsb_map', 'adsb_weather', 'adsb_compare', 'vhf_dashboard', 'spectrum', 'station', 'dongles', 'sstv_gallery', 'wspr_gallery', 'cw_gallery', 'hell_gallery', 'qrss_gallery', 'log_search'):
            with self.subTest(name=name):
                self.assertIn(b'id="ituner-button-typography"', inject_button_typography((root / (name + '.html')).read_bytes(), theme={}))

    def test_theme_families_and_scale_bounds(self):
        for style, family in (('current', 'Roboto'), ('clean', 'Liberation Sans'), ('instrument', 'Liberation Mono'), ('readable', 'DejaVu Sans')):
            self.assertIn(family.encode(), inject_button_typography(PAGE, theme=dict(font_style=style)))
        self.assertIn(b'font-size:21.6px', inject_button_typography(PAGE, theme=dict(text_scale_percent=999)))
        self.assertIn(b'font-size:14.4px', inject_button_typography(PAGE, theme=dict(text_scale_percent=0)))

    def test_runtime_theme_read_at_request_time(self):
        from unittest.mock import patch
        import sys
        from types import SimpleNamespace
        runtime = dict(text_scale_percent=80)
        with patch.dict(sys.modules, theme_system=SimpleNamespace(runtime_theme=runtime)):
            self.assertIn(b'font-size:14.4px', inject_button_typography(PAGE))
            runtime['text_scale_percent'] = 120
            self.assertIn(b'font-size:21.6px', inject_button_typography(PAGE))


if __name__ == '__main__':
    unittest.main()
