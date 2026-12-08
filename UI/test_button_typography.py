"""Button roles, HOME consistency, and one-pass THEME scaling contracts."""
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import kiwi_gl_display as ui
import theme_system
from decoder_style import DecoderStyle
from ui_style import APP_UI_STYLE


class ButtonTypographyTests(unittest.TestCase):
    def setUp(self):
        self.theme = patch.dict(theme_system.runtime_theme, text_scale_percent=100, font_style='current')
        self.theme.start()
        self.addCleanup(self.theme.stop)

    def test_home_and_workspace_share_typography(self):
        workspace, home = APP_UI_STYLE.button, APP_UI_STYLE.home_button
        self.assertEqual((workspace.label_size, workspace.title_size, workspace.subtitle_size), (18, 18, 14))
        self.assertFalse(workspace.subtitle_bold)
        self.assertEqual((home.label_size, home.title_size, home.subtitle_size), (18, 18, 14))
        self.assertFalse(home.subtitle_bold)

    def test_navigation_keeps_home_title_and_subtitle_sizes(self):
        visual=SimpleNamespace(text=(255,255,255), fill=(0,0,0))
        for home, expected in ((True, (18,14)), (False, (18,14))):
            with self.subTest(home=home), patch.object(ui,'draw_styled_button_frame',return_value=visual), patch.object(ui,'draw_text') as text, patch.object(ui,'ui_button_pressed',return_value=False):
                cache = SimpleNamespace(texture=lambda label, *a, **k: (None, len(label) * 10, 20))
                ui.draw_navigation_button(cache,(1034,60,1270,130),'TITLE','SUBTITLE',home=home)
                self.assertEqual(tuple(c.args[5] for c in text.call_args_list),expected)
                self.assertEqual(tuple(c.args[6] for c in text.call_args_list),(True,False))

    def test_system_navigation_preserves_network_caption_and_fits_long_labels(self):
        visual = SimpleNamespace(text=(255,255,255), fill=(0,0,0))
        cache = SimpleNamespace(texture=lambda label, *a, **k: (None, len(label) * 10, 20))
        with patch.object(ui,'draw_styled_button_frame',return_value=visual), patch.object(ui,'draw_text') as text, patch.object(ui,'ui_button_pressed',return_value=False):
            ui.draw_navigation_button(cache,(0,0,236,70),'Wi-Fi / ETHERNET','LONG SECONDARY LABEL THAT CANNOT FIT',home=False)
        title, subtitle = text.call_args_list
        self.assertEqual(title.args[3],'Wi-Fi / ETHERNET')
        self.assertTrue(subtitle.args[3].endswith('…'))
        self.assertLessEqual(len(subtitle.args[3]) * 10,228)
        self.assertEqual((title.args[5],subtitle.args[5]),(18,14))

    def test_long_navigation_title_wraps_without_shrinking_or_losing_words(self):
        visual = SimpleNamespace(text=(255,255,255), fill=(0,0,0))
        cache = SimpleNamespace(texture=lambda label, *a, **k: (None, len(label) * 10, 20))
        with patch.object(ui,'draw_styled_button_frame',return_value=visual), patch.object(ui,'draw_text') as text, patch.object(ui,'ui_button_pressed',return_value=False):
            ui.draw_navigation_button(cache,(0,0,114,70),'MICROPHONE BOOST','USB',home=False)
        title1, title2, subtitle = text.call_args_list
        self.assertEqual(title1.args[3] + title2.args[3],'MICROPHONEBOOST')
        self.assertEqual((title1.args[5],title2.args[5],subtitle.args[5]),(18,18,14))
        self.assertLess(title1.args[2],title2.args[2])
        self.assertLess(title2.args[2],subtitle.args[2])

    def test_long_navigation_action_without_subtitle_wraps_at_same_size(self):
        visual = SimpleNamespace(text=(255,255,255), fill=(0,0,0))
        cache = SimpleNamespace(texture=lambda label, *a, **k: (None, len(label) * 15, 20))
        with patch.object(ui,'draw_styled_button_frame',return_value=visual), patch.object(ui,'draw_text') as text, patch.object(ui,'ui_button_pressed',return_value=False):
            ui.draw_navigation_button(cache,(0,0,114,70),'SHUT DOWN','',home=False)
        top, bottom = text.call_args_list
        self.assertEqual((top.args[3],bottom.args[3]),('SHUT','DOWN'))
        self.assertEqual((top.args[5],bottom.args[5]),(18,18))
        self.assertEqual((top.args[2] + bottom.args[2]) / 2,35)

    def test_shared_back_is_same_size_as_workspace_action(self):
        with patch.object(ui,'draw_styled_text_button') as button:
            ui.draw_shared_back_button(None,(1034,728,1270,792))
        self.assertEqual(button.call_args.args[2],'BACK')
        self.assertEqual(button.call_args.kwargs['size'],18)

    def test_receiver_actions_do_not_inherit_small_informational_badges(self):
        box = (1034,728,1270,792)
        with patch.object(ui,'draw_selection_button') as button, patch.object(ui,'draw_shared_back_button') as back:
            ui.draw_receiver_filter_button(None,box,'ALL')
            ui.draw_receiver_back_button(None,box)
        self.assertEqual(button.call_args.kwargs.get('size',APP_UI_STYLE.button.label_size),18)
        self.assertEqual(back.call_args.kwargs.get('size',ui.BACK_BUTTON_FONT_SIZE),18)
        self.assertEqual(ui.RECEIVER_LIST_THEME.label_size,13)

    def test_decoder_subtitle_uses_secondary_role_and_keeps_action_bounds(self):
        drawing=Mock();drawing.ui_button_pressed.return_value=False
        drawing.fit_station_text.side_effect=lambda cache,label,*args:label
        workspace=DecoderStyle();workspace.ui=drawing;workspace.actions=[]
        box=(10,100,246,164)
        workspace.decoder_button(None,box,'MICROPHONE',('select',None),subtitle='USB')
        title,subtitle=drawing.draw_text.call_args_list
        self.assertEqual((title.args[5],title.args[6]),(18,True))
        self.assertEqual((subtitle.args[5],subtitle.args[6]),(14,False))
        self.assertEqual(workspace.actions,[(box,('select',None))])

    def test_text_cache_applies_theme_scale_exactly_once(self):
        for scale,expected in ((80,14),(100,18),(120,22)):
            with self.subTest(scale=scale), patch.dict(theme_system.runtime_theme,text_scale_percent=scale), patch.object(ui.pygame.font,'init'), patch.object(ui.pygame.font,'SysFont') as font, patch.object(ui,'resolve_font_path',return_value=None):
                cache=ui.TextCache()
                cache.font(18,bold=True,family=APP_UI_STYLE.button.font_family)
                self.assertEqual(font.call_args.args[1],expected)
                self.assertTrue(font.call_args.kwargs['bold'])

    def test_workspace_font_family_still_follows_selected_theme(self):
        with patch.dict(theme_system.runtime_theme,font_style='readable'), patch.object(ui.pygame.font,'init'), patch.object(ui.pygame.font,'Font') as font:
            cache=ui.TextCache()
            cache.font(18,bold=True,family=APP_UI_STYLE.button.font_family)
            self.assertTrue(str(font.call_args.args[0]).endswith('DejaVuSans-Bold.ttf'))
            self.assertEqual(font.call_args.args[1],18)
