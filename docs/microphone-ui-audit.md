> Historical audit of the initial ES8316 implementation (4 December 2026).
> The USB and monitoring extension is summarized below; its tests were run by
> the primary agent, not a new independent UI/UX agent review.

# Microphone settings: UI/UX audit and validation

## Scope and evidence

This audit covers the native application screens and their current audio sources.
It distinguishes local microphone capture from receiver audio, IQ recording, and
the physical PTT button. Findings are based on the source in this checkout, not
on assumed capabilities of the radio hardware or companion browser applications.

The requested feature is a local microphone setup and level check. The accepted
bench starting point is ES8316 analog PGA gain **0 dB**, capture attenuation
**0 dB**, and **Mic Boost OFF**. Those settings yielded recognizable speech with
the user's connected microphone. They do not prove compatibility with every
microphone or connector adapter.

## Screen-by-screen findings

| Screen or function | Existing source and purpose | Microphone decision |
| --- | --- | --- |
| SYSTEM | Shared hardware/application configuration in `UI/kiwi_gl_display.py`, `SETTINGS_MENU_ITEMS` | Primary **MIC** entry. Keep the existing bottom-aligned group and fixed BACK. |
| APPS / SYSTEM → TOOLS | Diagnostics in `draw_tests_panel()`; AUDIO TEST generates a sine wave | Add **MIC CHECK** in the unused cell beside AUDIO TEST. Open the same MIC workspace and return to APPS. |
| HOME / DUAL RX | Network/USB receiver audio and RF displays | No mic switch or live mic capture. This work must not change the listening source. |
| AUDIO / ADVANCED | Received-audio volume, DSP, squelch, passband, backend selection | Preserve these receive controls. Do not mix mic gain with receiver AGC, RNNoise, or speaker volume. |
| CAPTIONS | Receiver workers, including `publish_fmdx_pcm()`, feed received PCM into transcription/callsign queues | No mic source is currently implemented. A future microphone transcription source needs explicit source selection and routing, not just a settings shortcut. |
| WSPR | Receiver capture cycles and WSPR decode workers in `UI/kiwi_gl_display.py` | Receive only; no mic control needed. |
| SSTV | `UI/sstv_monitor.py` connects to Kiwi SND and assembles received PCM | Receive only; no mic control needed. |
| Hell RX / QRSS / CW MORSE | `UI/hell_monitor.py`, `qrss_monitor.py`, and `cw_monitor.py` use receiver sessions | Receive only; no mic control needed. CW audio fallback is receiver audio, not the mic jack. |
| ADS-B | `UI/adsb_monitor.py` manages RTL/readsb reception | RF data only; no mic control needed. |
| AIS / APRS / rtl_433 / Meteor-M / CubeSat / Radiosonde | `UI/vhf_monitor.py` acquires a SoapySDR receiver and routes IQ or demodulated PCM to the decoder | No mic control needed. APRS `ADEVICE stdin` receives SDR frontend PCM; it does not select a local audio input. |
| SPECTRUM ANALYZER | SDR IQ survey and investigation workspace | No mic control needed. |
| Receiver lists / RADIO-USER / USB-RADIOS | Receiver identity, station data, hardware assignment | No mic control needed. Keep microphone settings separate from RF receiver selection. |
| Smart Seek REC / Transcribe preview | `UI/smart_seek_view.py::draw_tool_preview()` explicitly displays interface-preview placeholders | Not a working local recording workflow; do not imply this feature makes REC operational. |
| AUDIO TEST | `UI/audio_test.py` plays generated PCM and temporarily owns output | Keep as an output test. MIC CHECK owns capture only and does not play back. |
| Microphone WAV recording / export | This conversation used terminal `arecord` and file copies; the native app has no equivalent mic recorder/export workflow | The requested level check does not silently record. A future explicit Record/Stop/Play/Export workflow should reuse MIC settings and arbitrate output playback separately. |
| USB / Bluetooth audio selection | Playback uses the selected output backend/device; no general local capture-device selector is implemented | MIC CHECK initially targets the verified CM5 ES8316 input by card name. Do not equate USB RF receivers with USB microphones, or silently select a Bluetooth/headset/default capture device. |
| V4 physical PTT | `apply_v4_button()` explicitly logs `ptt unassigned` | Remains unassigned; this feature does not introduce transmission. |
| Icom RC-28 TRANSMIT button | RC-28 handler uses it to cycle Tune/Zoom dial mode | Preserve the existing assignment; its label is not evidence of an RF transmit path. |
| Ground Station / Satvisor | `UI/web_app_preview.py` launches separately installed browser applications | No native microphone integration is established. Do not grant browser microphone access or alter those applications. |
| DISPLAY, network, CPU, updates and power screens | Non-audio configuration and lifecycle controls | No mic entry needed; leaving MIC or closing the app must release capture. |

## Interaction design

- One shared MIC workspace, reached from SYSTEM or APPS; BACK retraces the opener.
- Opening the page does not begin capture. **START CHECK** explicitly opens the
  named CM5 codec; **STOP CHECK**, BACK, navigation away, and app shutdown release it.
- Show a large level meter, numeric dBFS peak/RMS values, and a textual status.
  A visible signal is not proof of intelligible speech: use level wording such as
  **SIGNAL PRESENT** or **LEVEL OK**, not **MIC WORKING**.
- Expose analog gain in actual dB steps rather than a percentage. Keep Mic Boost
  off as the baseline; identify clipping and suggest lowering gain if it occurs.
- Explain that the check neither plays audio nor saves a recording. The receiver
  audio source remains unchanged; mute radio playback manually to isolate speech
  if its sound is being picked up acoustically by the microphone.
- Distinguish quiet input, clipping, stopped capture, unavailable codec, and a busy
  capture device. Do not silently fall back to a laptop/default microphone.
- Preserve existing theme tokens, button rendering, side-aware BACK geometry,
  footer, and touch-target sizes. Keep instructions readable within 1280 × 800.

## Implemented behavior

`UI/microphone_settings.py` provides the shared full-screen level-check workspace.
`UI/microphone_control.py` provides asynchronous ALSA capture and settings, naming
the ES8316 card rather than selecting whichever capture device happens to be
default. `UI/kiwi_gl_display.py` integrates SYSTEM → MIC and APPS → MIC CHECK.

The workspace provides explicit START/STOP, peak/RMS dBFS, clipping indication,
discrete analog gain, Mic Boost, and persisted microphone preferences. It uses
the existing themed button and status-footer renderers. The microphone check is
not connected to the radio DSP, caption queues, recorder previews, or transmit
controls.

## Independent validation

The UI/UX audit agent ran the following against the implementation:

```sh
PYTHONPATH=UI /private/tmp/ituner-merge-venv/bin/python -m unittest \
  UI.test_microphone_control UI.test_microphone_settings \
  UI.test_system_network_menu UI.test_audio_test
```

**37 tests passed after the review corrections.** Coverage includes explicit capture start, BACK cleanup and
origin retention, controller shutdown, gain without boost changes, disabled
controls, missing-device retry, left/right rail geometry, 8 px BACK spacing,
meter guidance, SYSTEM/APPS destinations, existing SYSTEM network placement,
and the independent sine-wave output-test behavior. Backend coverage includes
calibrated PCM measurements, initial transient suppression, clipping hold,
missing codec, busy input without mixer writes, cancellation before acquisition,
stale/ended capture, persistence, pending discovery, and process cleanup.

Source review additionally checked that navigation changes release microphone
capture; V4 MODE/BAND/MAP/DISPLAY/SCAN use that common teardown; hardware power
opens its chooser after closing MIC; ESC closes MIC and restores its opener.
The physical PTT assignment remains unchanged.

Native OpenGL fixture renders were inspected for live/right, clipping/left,
unavailable/right, and SYSTEM menu states. The text and controls fit the 1280 × 800 canvas;
status is expressed in text as well as color, and BACK remains on the selected
theme side. The renders validate layout with supplied state, not actual touch
operation on the device.

The root agent separately exercised the backend on the live CM5: device refresh,
live capture levels, stop, restart, and close completed, the worker exited, and
the running app remained active with zero service restarts. This is backend
hardware validation only. The new UI has not been deployed or physically
touch-tested as part of this audit.

## Review findings resolved

- Unavailable-device wording now identifies missing CM5 capture/audio setup;
  generic errors no longer instruct the user to stop another recording as though
  every error meant a busy device.
- Capture now opens and returns PCM before shared mixer settings are applied.
  The busy-input and cancellation tests verify that failure before acquisition
  performs no mixer writes.
- The level label is **LEVEL OK**, not a claim that the microphone is compatible
  or that speech is intelligible.
- App shutdown uses a bounded controller close-and-wait; normal BACK remains
  asynchronous and responsive.

No additional blocking UI/UX findings remained in the inspected implementation
and fixture states. This does not substitute for a physical touchscreen check
or the user's listening judgment.

## Subsequent deployment

After this review, the user requested deployment. On 4 December 2026 the new
UI was installed and restarted successfully: active/running, fresh ready marker,
zero automatic restarts, and matching deployed hashes. The 26 staged microphone
controller/UI tests passed on the CM5 before replacement. See
[deployment details and rollback location](cm5-microphone.md#deployment).
The earlier distinction between rendered review, hardware controller testing,
and physical touchscreen acceptance still applies.

## USB and monitoring extension — 7 December 2026

The page now selects onboard or USB capture, exposes device-specific gain and
USB automatic gain where available, and provides explicit HEAR MYSELF monitoring.
SYSTEM and tools entries use the full MICROPHONE label; SYSTEM identifies the
selected USB or MICROPHONE JACK input in its subtitle. Device changes stop the
current check, and missing selected devices never silently fall back.

Monitoring temporarily owns the existing audio output through the established
radio handoff. It bypasses the network jitter reserve and does not enter audio
history, recording, captions, decoders, or transmission. STOP/BACK and errors
release playback before capture teardown and restore radio output ownership.
Both sidebar layouts were rendered and inspected. Sixty focused CM5 tests passed;
the final cleanup/scheduling assertions passed in the 29-test backend rerun.
Twelve final hardware switching checks passed without underruns. See
[the current validation and deployment record](cm5-microphone.md#final-usbmonitoring-validation--7-december-2026).
