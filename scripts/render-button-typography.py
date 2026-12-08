#!/usr/bin/env python3
"""Render deterministic native button fixtures without audio or device capture.

Example on CM5:
 SDL_VIDEODRIVER=offscreen python3 scripts/render-button-typography.py \
   --ui-path /tmp/ituner-typography-stage/UI --output /tmp/typography \
   --scales 80 100 120 --fonts current readable --screens microphone audio controls

HOME/SYSTEM fixture captures use their uncomposed right rail. Their left-side
composition needs a live-app check; full-width workspaces render both actual
side-aware positions. No synthetic data implies live device results.
"""
import argparse
import copy
import json
from pathlib import Path
import sys
from types import SimpleNamespace

parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument('--ui-path',type=Path,default=Path(__file__).resolve().parents[1]/'UI')
parser.add_argument('--output',type=Path,required=True)
parser.add_argument('--scales',type=int,nargs='+',default=[80,100,120])
parser.add_argument('--fonts',nargs='+',default=['current'])
parser.add_argument('--sides',nargs='+',default=['right','left'])
parser.add_argument('--screens',nargs='+',default=['home','system','microphone','audio','power','controls'])
args=parser.parse_args()
sys.path.insert(0,str(args.ui_path.resolve()))
import kiwi_gl_display as ui
import theme_system
from ui_style import APP_UI_STYLE
from decoder_style import DecoderStyle
from microphone_control import MicDevice,MicSnapshot
from microphone_settings import MicrophoneSettingsWorkspace
from audio_test import AudioTestWorkspace
import system_power
from PIL import Image

ui.DESKTOP_MODE=True;ui.NATIVE_W=1280;ui.NATIVE_H=800;ui.LCD_800_MODE=True
ui.setup_gl(desktop=True)
cache=ui.TextCache()
args.output.mkdir(parents=True,exist_ok=True)
base=copy.deepcopy(theme_system.runtime_theme)
metadata=[]
mic=MicSnapshot(available=True,usb=True,selected='Set:0',device_label='C-Media USB Headphone Set',
 devices=(MicDevice('CM5ES8316:0','CM5ES8316',0,'CM5 MICROPHONE JACK'),MicDevice('Set:0','Set',0,'C-Media USB Headphone Set',True)),
 gain_max=16,gain_index=1,gain_label='6%',agc_supported=True,testing=True,status='testing',peak_dbfs=-18,rms_dbfs=-28)
workspace=MicrophoneSettingsWorkspace(ui,SimpleNamespace(snapshot=lambda:mic))
audio=AudioTestWorkspace(ui,SimpleNamespace(audio=True),None)
audio.test=SimpleNamespace(snapshot=lambda:dict(running=False,status='Ready',remaining=0))
power=SimpleNamespace(hardware=True,action=None,available=True,busy=False,message='',poll=lambda:None)
controls=DecoderStyle();controls.ui=ui;controls.actions=[]

for font in args.fonts:
 for scale in args.scales:
  for side in args.sides:
   theme=copy.deepcopy(base);theme.update(font_style=font,text_scale_percent=scale,sidebar=side)
   theme_system.apply_theme(theme)
   for screen in args.screens:
    if screen in ('home','system','digital','power') and side=='left':continue
    ui.draw_logical_rect(0,0,1280,800,APP_UI_STYLE.palette.background)
    if screen in ('home','system','digital'):
     ui.draw_lcd_navigation(cache,settings_open=screen=='system',digital_open=screen=='digital')
    elif screen=='microphone':workspace.draw(cache)
    elif screen=='audio':audio.draw(cache,.5)
    elif screen=='power':system_power.draw(power,ui,cache)
    elif screen=='controls':
     x=32 if side=='right' else 288
     for i,(title,subtitle) in enumerate((('MICROPHONE BOOST','OFF'),('REFRESH INPUTS',''),('STOP CHECK',''),('DEFAULT RECEIVER','AVAILABLE'),('VERY LONG RECEIVER NAME','A secondary label that exceeds its slot'))):
      controls.decoder_button(cache,(x,60+i*90,x+236,124+i*90),title,('fixture',i),subtitle=subtitle)
     controls.draw_back(cache)
    else:raise ValueError(screen)
    ui.GL.glFinish()
    pixels=ui.GL.glReadPixels(0,0,1280,800,ui.GL.GL_RGB,ui.GL.GL_UNSIGNED_BYTE)
    filename=f'{screen}-{side}-{font}-{scale}.png'
    Image.frombytes('RGB',(1280,800),pixels).transpose(Image.Transpose.FLIP_TOP_BOTTOM).save(args.output/filename)
    labels={s:cache.font(APP_UI_STYLE.button.title_size,bold=True,family=APP_UI_STYLE.button.font_family).size(s)[0]
            for s in ('MICROPHONE','MICROPHONE BOOST','REFRESH INPUTS','BACK')}
    metadata.append(dict(file=filename,screen=screen,side=side,font=font,scale=scale,
      base_title=APP_UI_STYLE.button.title_size,base_subtitle=APP_UI_STYLE.button.subtitle_size,
      effective_title=theme_system.scaled_text_size(APP_UI_STYLE.button.title_size),title_widths=labels))
(args.output/'manifest.json').write_text(json.dumps(metadata,indent=2)+'\n')
ui.pygame.quit()
print(f'Rendered {len(metadata)} fixtures in {args.output}')
