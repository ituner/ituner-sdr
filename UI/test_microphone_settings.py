"""Microphone UI contract: explicit capture, navigation, levels, and touch bounds."""
import math
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

import theme_system
from microphone_settings import MicrophoneSettingsWorkspace, level_fraction, level_guidance
from ui_chrome import RAIL_BACK_BOX


def snapshot(**overrides):
    values = dict(available=True, status='idle', message='Ready', testing=False,
                  gain_index=1, gain_db=0, boost=False, peak_dbfs=-18, rms_dbfs=-28,
                  clipping=False, has_signal=True, settings_busy=False)
    values.update(overrides)
    return SimpleNamespace(**values)


class MicrophoneSettingsTests(unittest.TestCase):
    def setUp(self):
        self.ui = Mock()
        self.ui.contains.side_effect = lambda b,x,y: b[0] <= x < b[2] and b[1] <= y < b[3]
        self.ui.fit_station_text.side_effect = lambda cache,text,*args: text
        self.ui.ui_button_pressed.return_value = False
        self.controller = Mock()
        self.controller.snapshot.return_value = snapshot()
        self.workspace = MicrophoneSettingsWorkspace(self.ui, self.controller)
        self.side = patch.dict(theme_system.runtime_theme, sidebar='right')
        self.side.start()
        self.addCleanup(self.side.stop)

    def draw(self):
        with patch('decoder_style.draw_status_clock', return_value='12:34:56 UTC'):
            self.workspace.draw(None)

    def tap_action(self, kind):
        box = next(box for box,action in self.workspace.actions if action[0] == kind)
        self.workspace.tap((box[0]+box[2])/2,(box[1]+box[3])/2)

    def test_enter_only_refreshes_and_start_requires_a_tap(self):
        self.workspace.show('apps')
        self.assertTrue(self.workspace.open)
        self.assertEqual(self.workspace.parent, 'apps')
        self.controller.refresh.assert_called_once()
        self.controller.start_test.assert_not_called()
        self.draw()
        self.tap_action('start')
        self.controller.start_test.assert_called_once()

    def test_back_stops_capture_and_retains_origin(self):
        self.workspace.show('settings')
        self.controller.snapshot.return_value = snapshot(testing=True, status='testing')
        self.draw()
        self.tap_action('back')
        self.assertFalse(self.workspace.open)
        self.assertEqual(self.workspace.parent, 'settings')
        self.controller.stop_test.assert_called_once()

    def test_shutdown_releases_controller(self):
        self.workspace.shutdown()
        self.controller.stop_test.assert_called_once()
        self.controller.close.assert_called_once_with(wait=True)

    def test_small_gain_step_does_not_enable_boost(self):
        self.draw()
        box = next(b for b,a in self.workspace.actions if a == ('gain',1))
        self.workspace.tap((box[0]+box[2])/2,(box[1]+box[3])/2)
        self.controller.set_gain.assert_called_once_with(2)
        self.controller.set_boost.assert_not_called()

    def test_busy_settings_disable_gain_but_stop_and_back_work(self):
        self.controller.snapshot.return_value = snapshot(testing=True, settings_busy=True)
        self.draw()
        kinds = [action[0] for _,action in self.workspace.actions]
        self.assertNotIn('gain', kinds)
        self.assertNotIn('boost', kinds)
        self.assertIn('stop', kinds)
        self.assertIn('back', kinds)

    def test_unavailable_offers_retry_without_capture(self):
        self.controller.snapshot.return_value = snapshot(available=False, status='unavailable')
        self.draw()
        kinds = [action[0] for _,action in self.workspace.actions]
        self.assertEqual(set(kinds), {'back','refresh'})
        self.tap_action('refresh')
        self.controller.refresh.assert_called_once()
        self.controller.start_test.assert_not_called()

    def test_layout_mirrors_rail_and_keeps_fixed_back_spacing(self):
        for side in ('left','right'):
            with self.subTest(side=side), patch.dict(theme_system.runtime_theme, sidebar=side):
                self.draw()
                back = next(b for b,a in self.workspace.actions if a[0]=='back')
                start = next(b for b,a in self.workspace.actions if a[0]=='start')
                self.assertEqual(back[0],10 if side=='left' else RAIL_BACK_BOX[0])
                self.assertEqual(back[2]-back[0],236)
                self.assertEqual(back[1]-start[3],8)
                for i,(box,_) in enumerate(self.workspace.actions):
                    self.assertGreaterEqual(box[3]-box[1],56)
                    for other,_ in self.workspace.actions[i+1:]:
                        self.assertFalse(box[0] < other[2] and other[0] < box[2]
                                         and box[1] < other[3] and other[1] < box[3])

    def test_meter_has_calibrated_scale_and_clear_clip_priority(self):
        self.assertEqual(level_fraction(-60),0)
        self.assertEqual(level_fraction(-30),.5)
        self.assertEqual(level_fraction(0),1)
        self.assertEqual(level_fraction(-120),0)
        self.assertEqual(level_fraction(math.nan),0)
        self.assertEqual(level_guidance(snapshot(testing=True, clipping=True))[0], 'CLIPPING')
        self.assertEqual(level_guidance(snapshot(testing=True, peak_dbfs=-50))[0], 'QUIET')
        self.assertEqual(level_guidance(snapshot(testing=True, peak_dbfs=-18))[0], 'LEVEL OK')
        self.assertEqual(level_guidance(snapshot(testing=False, clipping=True))[0], 'CHECK STOPPED')


class MicrophoneNavigationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import kiwi_gl_display
        cls.ui = kiwi_gl_display

    def test_system_and_apps_have_same_microphone_destination(self):
        ui = self.ui
        self.assertIn(('microphone','MICROPHONE'),ui.SETTINGS_MENU_ITEMS)
        self.assertEqual(ui.navigation_parent(ui.SETTINGS_MENU_ITEMS,'microphone'),'settings')
        x0,y0,x1,y1=ui.TEST_MIC_BOX
        self.assertEqual(ui.tests_option_at((x0+x1)/2,(y0+y1)/2),'microphone')
        x0,y0,x1,y1=ui.TEST_SINE_BOX
        self.assertEqual(ui.tests_option_at((x0+x1)/2,(y0+y1)/2),'audio_test')

    def test_system_mic_is_full_width_and_existing_pairs_are_preserved(self):
        ui = self.ui
        items = ui.SETTINGS_MENU_ITEMS
        boxes = {kind:ui.lcd_nav_box(i,len(items),True) for i,(kind,_) in enumerate(items)}
        self.assertEqual(boxes['microphone'][2]-boxes['microphone'][0],236)
        self.assertEqual(boxes['microphone'][1]-boxes['network'][3],8)
        for first,second in (('radio_info','usb_radios'),('stats','tests'),
                             ('system','updates'),('reboot','poweroff')):
            self.assertEqual(boxes[first][1],boxes[second][1])
            self.assertEqual(boxes[second][0]-boxes[first][2],8)
        self.assertEqual(boxes['settings_back'][1]-boxes['poweroff'][3],8)


if __name__ == '__main__':
    unittest.main()

class USBMicrophoneSettingsTests(MicrophoneSettingsTests):
    def test_usb_uses_device_gain_range_and_agc(self):
        from microphone_control import MicDevice
        self.controller.snapshot.return_value = snapshot(usb=True, selected='Set:0',
            devices=(MicDevice('CM5ES8316:0','CM5ES8316',0,'CM5 MIC JACK'),MicDevice('Set:0','Set',0,'C-Media USB Headphone Set',True)),
            device_label='C-Media USB Headphone Set',gain_max=16,gain_index=12,gain_label='75%',
            gain_supported=True,agc_supported=True,agc=False)
        self.draw()
        self.tap_action('gain')
        self.controller.set_gain.assert_called_once_with(11)
        self.tap_action('agc')
        self.controller.set_agc.assert_called_once_with(True)
        self.tap_action('device')
        self.controller.select_device.assert_called_once_with('CM5ES8316:0')
        self.assertNotIn('boost',[a[0] for _,a in self.workspace.actions])

    def test_hear_myself_toggle_is_explicit(self):
        self.draw()
        self.tap_action('monitor')
        self.controller.set_monitor.assert_called_once_with(True)
        self.controller.start_test.assert_not_called()
