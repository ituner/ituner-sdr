"""Local microphone settings and an explicit, capture-only level check."""
import math

from decoder_style import DecoderStyle, full_width_back_box
from microphone_control import GAIN_DB, MicrophoneController
from ui_style import APP_UI_STYLE


def level_fraction(dbfs):
    """The visible meter is a calibrated -60..0 dBFS scale."""
    if not math.isfinite(dbfs):
        return 0.0
    return max(0.0, min(1.0, (dbfs + 60.0) / 60.0))


def level_guidance(snapshot):
    if not snapshot.testing:
        return 'CHECK STOPPED', 'Start a check, then speak at your normal microphone distance.', 'secondary_text'
    if snapshot.status == 'starting':
        return 'STARTING', 'Waiting for microphone samples.', 'waiting'
    if snapshot.clipping:
        return 'CLIPPING', 'Lower MIC GAIN. Keep Mic Boost off unless the microphone needs it.', 'danger_border'
    if snapshot.peak_dbfs > -6:
        return 'TOO HIGH', 'Lower MIC GAIN slightly to leave room for louder speech.', 'waiting'
    if snapshot.peak_dbfs < -40:
        return 'QUIET', 'Speak normally. If the level stays low, increase MIC GAIN one step.', 'secondary_text'
    if snapshot.peak_dbfs < -24:
        return 'LOW LEVEL', 'Increase MIC GAIN a little if your normal speech stays here.', 'waiting'
    return 'LEVEL OK', 'Keep normal speech peaks around -24 to -6 dBFS.', 'ready'


class MicrophoneSettingsWorkspace(DecoderStyle):
    def __init__(self, ui, controller=None):
        self.ui = ui
        self.controller = controller if controller is not None else MicrophoneController()
        self.open = False
        self.parent = 'settings'
        self.actions = []

    def show(self, parent='settings'):
        self.parent = parent
        self.open = True
        self.controller.refresh()

    def close(self):
        self.controller.stop_test()
        self.open = False

    def shutdown(self):
        self.close()
        # Only the application's final cleanup waits. BACK remains immediate,
        # but process exit must let the worker terminate its arecord child.
        self.controller.close(wait=True)

    def tap(self, x, y):
        for box, action in self.actions:
            if not self.ui.contains(box, x, y):
                continue
            kind, value = action
            snapshot = self.controller.snapshot()
            if kind == 'back':
                self.close()
            elif kind == 'stop':
                self.controller.stop_test()
            elif kind == 'start':
                self.controller.start_test()
            elif kind == 'refresh':
                self.controller.refresh()
            elif kind == 'gain' and not snapshot.settings_busy:
                self.controller.set_gain(max(0, min(len(GAIN_DB) - 1, snapshot.gain_index + value)))
            elif kind == 'boost' and not snapshot.settings_busy:
                self.controller.set_boost(not snapshot.boost)
            return

    def draw(self, cache):
        ui, snapshot = self.ui, self.controller.snapshot()
        palette = APP_UI_STYLE.palette
        self.actions = []
        back = full_width_back_box()
        rail_x = back[0] - 10
        offset = 256 if rail_x == 0 else 0
        left, right = offset + 32, offset + 992
        ui.draw_logical_rect(0, 0, 1280, 800, self.BG)
        ui.draw_logical_rect(rail_x, 0, rail_x + 256, 800, palette.sidebar)
        ui.draw_logical_line(rail_x, 44, rail_x + 256, 44, palette.divider, 1)

        def text(x, y, label, size=20, color=None, anchor='lm'):
            ui.draw_text(cache, x, y, label, color or self.TEXT, size,
                         size >= 24, False, anchor, family=APP_UI_STYLE.button.font_family)

        text(rail_x + 128, 24, 'MIC', 20, palette.sidebar_title, 'cm')
        text(left, 42, 'MICROPHONE', 28)
        text(left, 83, 'Check your voice level before using the microphone.', 20, self.MUTED)
        text(left, 120, 'CM5 MIC JACK', 18, self.MUTED)

        title, hint, role = level_guidance(snapshot)
        if snapshot.status == 'checking':
            title = 'CHECKING MIC'
            hint = 'Reading the microphone device and its current settings.'
            role = 'waiting'
        elif not snapshot.available:
            title = 'MIC UNAVAILABLE'
            hint = 'CM5 capture device unavailable. Check audio setup, then RETRY.'
            role = 'waiting'
        elif snapshot.status in ('error', 'busy'):
            title = 'MIC BUSY' if snapshot.status == 'busy' else 'CHECK FAILED'
            hint = ('Stop other microphone recordings, then try the check again.'
                    if snapshot.status == 'busy' else
                    'Check the microphone connection and audio setup, then try again.')
            role = 'waiting'
        text(left, 184, title, 28, self.color(role))
        peak = f'{snapshot.peak_dbfs:.1f}' if snapshot.testing and snapshot.peak_dbfs > -90 else '--'
        rms = f'{snapshot.rms_dbfs:.1f}' if snapshot.testing and snapshot.rms_dbfs > -90 else '--'
        text(right, 184, f'PEAK  {peak} dBFS', 24, anchor='rm')

        # A single large meter is legible at arm's length. Peak is the fill;
        # average level is a separate line so it cannot hide transient peaks.
        x0, x1, y0, y1 = left, right, 232, 300
        ui.draw_logical_rect(x0, y0, x1, y1, palette.meter_off)
        for a, b, color in ((-24, -6, palette.ready), (-6, 0, palette.waiting)):
            ui.draw_logical_rect(x0 + (x1-x0)*level_fraction(a), y1+7,
                                 x0 + (x1-x0)*level_fraction(b), y1+11, color)
        if snapshot.testing:
            fill = palette.meter_hot if snapshot.clipping else palette.meter_on
            ui.draw_logical_rect(x0, y0, x0 + (x1-x0)*level_fraction(snapshot.peak_dbfs), y1, fill)
            average_x = x0 + (x1-x0)*level_fraction(snapshot.rms_dbfs)
            ui.draw_logical_line(average_x, y0, average_x, y1, self.TEXT, 3)
        for value in (-60, -48, -36, -24, -12, 0):
            tick = x0 + (x1-x0)*level_fraction(value)
            text(tick, 332, str(value), 18, self.MUTED, 'cm')
        text(left, 378, f'AVERAGE  {rms} dBFS', 20)
        text(left, 427, hint, 19, self.color(role))
        text(left, 489, 'Keep Mic Boost OFF to start. Adjust gain one step at a time.', 19, self.MUTED)
        text(left, 524, 'The meter measures level, not speech quality or microphone compatibility.', 18, self.MUTED)
        text(left, 572, 'Level check only. No recording, speaker playback, or transmission.', 19, self.MUTED)
        text(left, 607, 'For a quiet test, mute radio playback. BACK stops the check.', 19, self.MUTED)

        # Sparse control group builds up from the existing fixed BACK geometry.
        bx0, by0, bx1, _ = back
        start = (bx0, by0-72, bx1, by0-8)
        boost = (bx0, by0-144, bx1, by0-80)
        gain_y = by0-216
        usable = snapshot.available and not snapshot.settings_busy
        text(rail_x+128, gain_y-68, 'MIC GAIN', 18, self.MUTED, 'cm')
        text(rail_x+128, gain_y-32, f'{snapshot.gain_db:g} dB', 28, anchor='cm')
        self.decoder_button(cache, (bx0,gain_y,bx0+114,gain_y+64), '−', ('gain',-1),
                            enabled=usable and snapshot.gain_index > 0, font_size=22)
        self.decoder_button(cache, (bx0+122,gain_y,bx1,gain_y+64), '+', ('gain',1),
                            enabled=usable and snapshot.gain_index < len(GAIN_DB)-1, font_size=22)
        self.decoder_button(cache, boost, 'MIC BOOST', ('boost',None),
                            subtitle='ON' if snapshot.boost else 'OFF', active=snapshot.boost,
                            enabled=usable, font_size=20)
        if snapshot.testing:
            label, action, enabled = 'STOP CHECK', 'stop', True
        elif not snapshot.available:
            label, action, enabled = 'RETRY', 'refresh', not snapshot.settings_busy
        else:
            label, action, enabled = 'START CHECK', 'start', usable
        self.decoder_button(cache, start, label, (action,None), active=snapshot.testing,
                            enabled=enabled, font_size=20)
        self.draw_back(cache)
        self.draw_status(cache, snapshot.message or title,
                         'Settings saved on change' if not snapshot.settings_busy else 'Applying microphone settings',
                         full_width=True)
