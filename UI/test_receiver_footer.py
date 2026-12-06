"""HOME footer follows source ownership, including startup and worker errors."""
import unittest
from types import SimpleNamespace
from unittest.mock import Mock
import kiwi_gl_display as ui

class ReceiverFooterTests(unittest.TestCase):
    def setUp(self):
        self.server='http://kiwi.test:8073'
        self.state=ui.SharedState(self.server,1115.,4,-95.,142,245,4,'am',True)
        self.receiver=Mock()
        self.receiver.snapshot.return_value={'device':'RTL2838UHIDIR 00000001','capabilities':SimpleNamespace(label='RTL-SDR')}
        self.capacity=Mock();self.capacity.snapshot.return_value=(1,4)
        self.stations=[('Saved Kiwi','Old location',self.server,1,4)]
    def footer(self):
        return ui.home_receiver_footer(self.state,self.receiver,self.server,self.stations,self.capacity)
    def test_usb_audio_and_waterfall_ownership_do_not_show_parked_server(self):
        for audio,waterfall in ((True,True),(True,False),(False,True)):
            self.state.set_external_audio(audio);self.state.set_external_waterfall(waterfall)
            self.capacity.reset_mock()
            self.assertEqual(self.footer(),('USB · RTL2838UHIDIR 00000001',None))
            self.capacity.refresh.assert_not_called();self.capacity.snapshot.assert_not_called()
    def test_network_return_restores_network_identity_and_capacity(self):
        self.state.set_external_audio(True);self.state.set_external_waterfall(True)
        self.footer()
        self.state.set_external_audio(False);self.state.set_external_waterfall(False)
        name,capacity=self.footer()
        self.assertIn('Saved Kiwi',name);self.assertEqual(capacity,(1,4))
        self.capacity.refresh.assert_called_once_with(self.server)
    def test_browsing_usb_settings_does_not_claim_network_home(self):
        self.receiver.is_running.return_value=False
        name,_=self.footer()
        self.assertIn('Saved Kiwi',name)
        self.receiver.snapshot.assert_not_called()
