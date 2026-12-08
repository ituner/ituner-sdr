"""SSTV touch workspace for the existing 1280 × 800 logical display."""
from collections import OrderedDict
import math
import socket
from sstv_monitor import PRESETS
from sstv_modes import MODE_COUNT
from ui_style import APP_UI_STYLE
from decoder_style import full_width_back_box


GALLERY_COLUMNS = 5
GALLERY_ROWS = 3
GALLERY_PAGE_SIZE = GALLERY_COLUMNS * GALLERY_ROWS


class SSTVWorkspace:
    def __init__(self, ui, manager):
        self.ui, self.manager = ui, manager
        self.open = False
        self.add_open = False
        self.edit_id = None
        self.decoders_open = False
        self.receiver_page = 0
        self.selected_server = ''
        self.preset = PRESETS[4]
        self.current = None
        self.page = 0
        self.filter_id = None
        self.enlarged = None
        self.delete_armed = None
        self.message = ''
        self.actions = []
        self.textures = OrderedDict()

    def footer_offset(self):
        return 256 if full_width_back_box()[0] == 10 else 0

    def footer_button(self, cache, box, *args, **kwargs):
        offset = self.footer_offset()
        self.button(cache, (box[0]+offset, box[1], box[2]+offset, box[3]), *args, **kwargs)

    def footer_text(self, cache, x, y, *args, **kwargs):
        self.text(cache, x+self.footer_offset(), y, *args, **kwargs)

    def show(self, server, frequency, mode):
        self.open = True
        self.decoders_open = False
        self.delete_armed = None
        self.current = ('Current dial', frequency, mode.lower())
        self.selected_server = self.ui.LOCAL_KIWI_SERVER or server
        self.manager.ensure_web()

    def swipe(self, start_x, start_y, x, y):
        direction = self.gallery_swipe_direction(start_x, start_y, x, y, (16, 80, 1260, 720))
        if not direction:
            return False
        images = self.manager.image_snapshot(self.filter_id)
        last = max(0, (len(images)-1)//GALLERY_PAGE_SIZE)
        self.page = max(0, min(last, self.page+direction))
        return True

    def gallery_swipe_direction(self, start_x, start_y, x, y, bounds):
        """One deliberate vertical swipe, starting in the gallery, per release."""
        if (not self.open or self.add_open or self.decoders_open or self.enlarged
                or getattr(self, 'field', None) is not None
                or getattr(self, 'reporting', None) is not None):
            return 0
        x0, y0, x1, y1 = bounds
        dx, dy = x-start_x, y-start_y
        if not (x0 <= start_x <= x1 and y0 <= start_y <= y1):
            return 0
        if abs(dy) < 60 or abs(dy) < abs(dx)*1.5:
            return 0
        return 1 if dy < 0 else -1

    def theme_color(self, role, original):
        # Resolve on each frame so existing workspaces follow theme switches.
        return getattr(APP_UI_STYLE.palette, role, original)

    def text(self, cache, x, y, value, size=18, color=None, width=None):
        width = max(1, min(width if width is not None else 1256-x, 1256-x))
        value = self.ui.fit_station_text(cache, str(value), width, size, False, False, APP_UI_STYLE.button.font_family)
        if color is None or color == (217, 233, 238):
            color = self.theme_color('text', (217, 233, 238))
        elif color in ((104, 234, 194), (126, 255, 212)):
            color = self.theme_color('ready', color)
        elif color in ((255, 190, 90), (255, 210, 103)):
            color = self.theme_color('waiting', color)
        elif color == (7, 18, 25):
            color = self.theme_color('focus_text', color)
        self.ui.draw_text(cache, x, y, str(value), color, size, False, False, 'lm', family=APP_UI_STYLE.button.font_family)

    def button(self, cache, box, title, action, subtitle='', active=False):
        title, subtitle = str(title).upper(), str(subtitle).upper()
        style = APP_UI_STYLE.button
        fit = getattr(self.ui, 'fit_station_text', None)
        if callable(fit):
            width = box[2]-box[0]-12
            title = fit(cache, title, width, style.title_size, True, False, style.font_family)
            if subtitle:
                subtitle = fit(cache, subtitle, width, style.subtitle_size, False, False, style.font_family)
        draw_button = getattr(self.ui, 'draw_styled_two_line_button', None)
        if callable(draw_button):
            draw_button(cache, box, title, subtitle, active=active)
        else:
            # Small mock UIs used by decoder tests need only the drawing
            # primitives; the application supplies the shared renderer above.
            visual = style.resolve(active=active)
            rounded = getattr(self.ui, 'draw_logical_rounded_rect', None)
            if callable(rounded):
                rounded(*box, style.radius, visual.fill, visual.border, visual.border_width)
            else:
                self.ui.draw_logical_rect(*box, visual.fill)
            x0, y0, x1, y1 = box
            family = style.font_family
            self.ui.draw_text(cache, (x0+x1)/2, (y0+y1)/2-(10 if subtitle else 0), title,
                              visual.text, style.title_size, True, False, 'cm', family=family)
            if subtitle:
                self.ui.draw_text(cache, (x0+x1)/2, (y0+y1)/2+10, subtitle,
                                  style.palette.secondary_text, style.subtitle_size, False, False, 'cm', family=family)
        self.actions.append((box, action))

    def image(self, key, box, *, fill=False, source_box=None):
        ui = self.ui
        cached = self.textures.get(key)
        try:
            path = getattr(self.manager.gallery, 'display_path', self.manager.gallery.image_path)(key)
            try:
                stamp = path.stat().st_mtime_ns
                if not cached or cached[0] != stamp:
                    surface = ui.pygame.image.load(str(path)).convert_alpha()
                    width, height = surface.get_size()
                    tex = ui.GL.glGenTextures(1)
                    ui.GL.glBindTexture(ui.GL.GL_TEXTURE_2D, tex)
                    for flag in (ui.GL.GL_TEXTURE_MIN_FILTER, ui.GL.GL_TEXTURE_MAG_FILTER):
                        ui.GL.glTexParameteri(ui.GL.GL_TEXTURE_2D, flag, ui.GL.GL_LINEAR)
                    ui.GL.glTexImage2D(ui.GL.GL_TEXTURE_2D, 0, ui.GL.GL_RGBA, width, height, 0,
                                      ui.GL.GL_RGBA, ui.GL.GL_UNSIGNED_BYTE, ui.pygame.image.tostring(surface, 'RGBA', False))
                    if cached:ui.GL.glDeleteTextures([cached[1]])
                    cached = stamp, tex, width, height
                    self.textures[key] = cached
                    while len(self.textures) > 2 * GALLERY_PAGE_SIZE + 1:
                        _, old = self.textures.popitem(last=False)
                        ui.GL.glDeleteTextures([old[1]])
            except (OSError, ValueError, ui.pygame.error):
                if not cached:return
            self.textures.move_to_end(key)
            _, tex, width, height = cached
            x0, y0, x1, y1 = box
            if fill:
                x, y, w, h = x0, y0, x1-x0, y1-y0
            else:
                scale = min((x1-x0)/width, (y1-y0)/height)
                w, h = width*scale, height*scale
                x, y = (x0+x1-w)/2, (y0+y1-h)/2
            uv = (0, 0, 1, 1) if source_box is None else (
                source_box[0]/width, source_box[1]/height,
                source_box[2]/width, source_box[3]/height)
            ui.draw_textured_quad(tex, x, y, x+w, y+h, *uv)
        except (OSError, ValueError, ui.pygame.error):
            pass  # An image may be pruned between snapshot and paint.

    def preview(self, cache, item, box):
        x0, y0, x1, y1 = box
        live = item['kind'] in ('receiving', 'processing')
        if item.get('has_image', True):
            self.image(item['id'], box)
        else:
            self.ui.draw_logical_rect(*box, self.theme_color('section_surface', (10, 25, 32, 255)))
            self.text(cache, x0+8, (y0+y1)/2-10, item['mode'], 17, width=x1-x0-16)
            self.text(cache, x0+8, (y0+y1)/2+13, 'Waiting for first lines…', 14, width=x1-x0-16)
        if live:
            label = 'Processing…' if item['kind'] == 'processing' else f"Receiving · {item['progress_pct']}%"
            self.ui.draw_logical_rect(x0, y0, x1, y0+25, self.theme_color('section_surface', (15, 67, 55, 255)))
            self.text(cache, x0+6, y0+13, label, 15, (126, 255, 212), width=x1-x0-12)
            self.ui.draw_logical_rect(x0, y1-5, x1, y1, self.theme_color('slider_track', (31, 69, 72, 255)))
            self.ui.draw_logical_rect(x0, y1-5, x0+(x1-x0)*max(0,min(100,item['progress_pct']))/100, y1, self.theme_color('ready', (104, 234, 194, 255)))

    def draw(self, cache, receivers):
        self.actions = []
        ui = self.ui
        ui.draw_logical_rect(0, 0, 1280, 800, self.theme_color('background', (7, 18, 25, 255)))
        if self.add_open:
            self.draw_add(cache, receivers)
            return
        if self.enlarged:
            item = next((row for row in self.manager.image_snapshot() if row['id'] == self.enlarged), None)
            if item:
                self.text(cache, 24, 34, f"{item['mode']} · {item['band']} · {item['freq_khz']/1000:.3f} MHz", 25)
                self.text(cache, 24, 66, f"{item['receiver']} · {item['capture_utc']} · {item['kind']}", 17, width=990)
                offset = self.footer_offset()
                self.preview(cache, item, (20+offset, 90, 1020+offset, 778))
                self.button(cache, full_width_back_box(), 'BACK', ('back_image', None))
                return
            self.enlarged = None
        self.text(cache, 20, 37, 'SSTV', 30, (104, 234, 194))
        self.text(cache, 138, 37, 'Decoders' if self.decoders_open else 'Image gallery', 24, width=156)
        self.button(cache, (546, 8, 782, 72), 'GALLERY' if self.decoders_open else 'DECODERS',
                    ('gallery' if self.decoders_open else 'decoders', None))
        self.button(cache, (790, 8, 1026, 72), 'ADD DECODER', ('add', None))
        if self.decoders_open:
            self.draw_decoders(cache)
            return
        images = self.manager.image_snapshot(self.filter_id)
        pages = max(1, math.ceil(len(images) / GALLERY_PAGE_SIZE))
        self.page = min(self.page, pages - 1)
        self.text(cache, 302, 37, f'{len(images)} · {self.page+1}/{pages}', 13, width=112)
        if not images:
            self.text(cache, 330, 350, 'Waiting for an SSTV transmission', 28)
            self.text(cache, 330, 394, 'Images appear here automatically.', 21)
            self.text(cache, 330, 428, 'Listening continues when you return Home.', 18)
        offset = self.page * GALLERY_PAGE_SIZE
        for index, item in enumerate(images[offset:offset + GALLERY_PAGE_SIZE]):
            x = 16 + (index % GALLERY_COLUMNS) * 250
            y = 88 + (index // GALLERY_COLUMNS) * 210
            box = (x, y, x+242, y+202)
            ui.draw_logical_rect(*box, self.theme_color('section_surface', (17, 34, 42, 255)))
            self.preview(cache, item, (x+4, y+4, x+238, y+164))
            self.text(cache, x+8, y+178, f"{item['mode']} · {item['band']} · {item['progress_pct']}%", 15, width=226)
            self.text(cache, x+8, y+194, item['capture_utc'].replace('T', ' ').replace('Z', ' UTC'), 13, width=226)
            self.actions.append((box, ('image', item['id'])))
        self.footer_button(cache, (16, 728, 130, 792), 'PREVIOUS', ('page', -1))
        self.footer_button(cache, (138, 728, 252, 792), 'NEXT', ('page', 1))
        self.footer_button(cache, (260, 728, 496, 792), 'ALL IMAGES', ('filter', None), active=self.filter_id is None)
        notice = self.message or self.manager.web_error
        if notice:
            self.footer_text(cache, 512, 758, notice, 16, width=506)
        else:
            self.footer_text(cache, 512, 744, 'Tap an image to enlarge' if not self.filter_id else 'Showing selected decoder · tap All images to clear', 15, width=506)
            self.footer_text(cache, 512, 772, f"Browser: {socket.gethostname().split('.')[0]}.local:{self.manager.web_port}/sstv", 15, width=506)

    def draw_decoders(self, cache):
        """Keep receiver operation on its own page, leaving gallery space for images."""
        ui = self.ui
        rows = self.manager.snapshot()
        images = self.manager.image_snapshot()
        if not rows:
            self.text(cache, 330, 340, 'No decoders yet', 28)
            self.text(cache, 330, 384, 'Choose Add decoder to select a receiver and frequency.', 21)
        for index, row in enumerate(rows):
            x = 16 + (index % 2) * 630
            y = 96 + (index // 2) * 202
            ui.draw_logical_rect(x, y, x+612, y+188, self.theme_color('section_surface', (17, 40, 47, 255)))
            self.actions.append(((x,y,x+612,y+120),('filter',row['id'])))
            item = next((item for item in images if item['session_id'] == row['id']), None)
            width = 370 if item else 580
            self.text(cache, x+16, y+24, f"{row['band']} · {row['freq_khz']/1000:.3f} MHz {row['mode'].upper()}", 21, width=width)
            self.text(cache, x+16, y+54, row['name'], 18, width=width)
            self.text(cache, x+16, y+83, row['status'], 17, (104, 234, 194), width=width)
            self.text(cache, x+16, y+109, row.get('detail') or row.get('last_decode') or '', 15, width=width)
            if item:
                box = (x+412, y+8, x+596, y+118)
                self.preview(cache, item, box)
                self.actions.append((box, ('image', item['id'])))
            running = row.get('running', False)
            for offset, label, action in (
                (0, 'STOP' if running else 'START', ('toggle', row['id'])),
                (1, 'EDIT', ('edit', row['id'])),
                (2, 'IMAGES', ('filter', row['id'])),
                (3, 'DELETE', ('delete', row['id'])),
            ):
                left=x+16+offset*122
                self.button(cache, (left, y+120, left+114, y+184), label, action)
        if self.delete_armed:
            ui.draw_logical_rect(16+self.footer_offset(), 714, 1018+self.footer_offset(), 792, self.theme_color('danger', (49, 30, 28, 255)))
            self.footer_text(cache, 32, 754, 'Delete decoder? Saved images are kept.', 20, width=690)
            self.footer_button(cache, (782, 728, 896, 792), 'DELETE', ('confirm_delete', self.delete_armed))
            self.footer_button(cache, (904, 728, 1018, 792), 'CANCEL', ('cancel_delete', None))
        else:
            self.footer_text(cache, 24, 756, self.message or 'Decoders keep listening while you browse the gallery or return Home.', 18, width=990)

    def draw_add(self, cache, receivers):
        self.text(cache, 30, 38, 'EDIT SSTV DECODER' if self.edit_id else 'ADD SSTV DECODER', 29, (104, 234, 194))
        self.text(cache, 30, 72, 'Choose receiver and frequency · one audio slot per decoder', 19)
        self.receiver_page = min(self.receiver_page, max(0, math.ceil(len(receivers)/3)-1))
        for index, station in enumerate(receivers[self.receiver_page*3:self.receiver_page*3+3]):
            name, location, server, used, total = self.ui.station_fields(station)
            y = 102+index*76
            self.button(cache, (30, y, 1250, y+64), name[:65], ('receiver', server),
                        (location or server)[:90], server == self.selected_server)
        self.button(cache, (30, 338, 144, 402), 'PREVIOUS', ('rxpage', -1))
        self.text(cache, 540, 365, f'{self.receiver_page+1} / {max(1, math.ceil(len(receivers)/3))}', 19)
        self.button(cache, (1136, 338, 1250, 402), 'NEXT', ('rxpage', 1))
        self.text(cache, 30, 425, 'ANALOG SSTV PRESETS · USB / LSB SELECTED AUTOMATICALLY', 18)
        for index, preset in enumerate(PRESETS):
            x = 30+index*122
            self.button(cache, (x, 448, x+114, 512), preset[0], ('preset', preset),
                        f'{preset[1]/1000:.3f} MHz {preset[2].upper()}', preset == self.preset)
        if self.current and 0 < self.current[1] <= 30000 and self.current[2] in ('usb', 'lsb'):
            self.button(cache, (30, 528, 266, 592), 'CURRENT DIAL', ('preset', self.current),
                        f'{self.current[1]/1000:.3f} MHz {self.current[2].upper()}', self.preset == self.current)
        self.text(cache, 282, 554, 'Regional activity varies; presets are receive-only.', 18)
        self.text(cache, 282, 584, f'{MODE_COUNT} analog modes · automatic detection · Kiwi: 0–30 MHz.', 17)
        self.footer_button(cache, (30, 728, 266, 792), 'CANCEL', ('cancel_add', None))
        self.footer_text(cache, 282, 750, self.message, 17, width=488)
        self.footer_button(cache, (782, 728, 1018, 792), 'SAVE CHANGES' if self.edit_id else 'START DECODER', ('create', None), active=True)

    def tap(self, x, y, receivers):
        action = next((a for box, a in reversed(self.actions) if self.ui.contains(box, x, y)), None)
        if action is None:
            return
        kind, value = action
        self.message = ''
        try:
            if kind == 'home': self.open = False
            elif kind == 'decoders': self.decoders_open = True
            elif kind == 'gallery':
                self.decoders_open = False
                self.delete_armed = None
            elif kind == 'edit':
                row = next(row for row in self.manager.configs if row['id'] == value)
                self.edit_id = value
                self.selected_server = row['server']
                self.preset = (row['band'], row['freq_khz'], row['mode'])
                self.receiver_page = next((i//3 for i, r in enumerate(receivers) if self.ui.station_fields(r)[2] == row['server']), 0)
                self.add_open = True
                self.delete_armed = None
            elif kind == 'add':
                self.edit_id = None
                self.add_open = True
                self.delete_armed = None
            elif kind == 'cancel_add': self.add_open = False
            elif kind == 'receiver': self.selected_server = value
            elif kind == 'rxpage': self.receiver_page = max(0, self.receiver_page+value)
            elif kind == 'preset': self.preset = value
            elif kind == 'create':
                station = next((row for row in receivers if self.ui.station_fields(row)[2] == self.selected_server), None)
                if station is not None:
                    name, _, server, _, _ = self.ui.station_fields(station)
                elif self.edit_id:
                    saved = next(row for row in self.manager.configs if row['id'] == self.edit_id and row['server'] == self.selected_server)
                    name, server = saved['name'], saved['server']
                else:
                    raise ValueError('Please select a receiver')
                if self.edit_id:
                    self.manager.update(self.edit_id, name, server, self.preset)
                else:
                    self.manager.add(name, server, self.preset)
                self.add_open = False
                self.filter_id = None
                self.decoders_open = True
                self.edit_id = None
                self.page = 0
            elif kind == 'toggle': self.manager.toggle(value)
            elif kind == 'delete': self.delete_armed = value
            elif kind == 'cancel_delete': self.delete_armed = None
            elif kind == 'confirm_delete':
                self.manager.delete(value)
                self.delete_armed = None
                if self.filter_id == value: self.filter_id = None
            elif kind == 'filter':
                self.filter_id, self.page = value, 0
                self.decoders_open = False
                self.delete_armed = None
            elif kind == 'image': self.enlarged = value
            elif kind == 'back_image': self.enlarged = None
            elif kind == 'page': self.page = max(0, self.page+value)
        except (ValueError, OSError, StopIteration) as exc:
            self.message = str(exc) or 'Please select a receiver'

    def close(self):
        for _, tex, _, _ in self.textures.values():
            self.ui.GL.glDeleteTextures([tex])
        self.textures.clear()
