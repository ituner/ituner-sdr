# CM5 microphone settings and level check

Open **SYSTEM → MICROPHONE**, or **TOOLS → MICROPHONE CHECK** (the APPS diagnostics page).
Both entries open the same settings. BACK returns to the page that opened MICROPHONE.

The page supports the CM5 carrier's ES8316 analog microphone jack and USB
ALSA capture devices. **MICROPHONE** cycles through connected devices; **REFRESH
INPUTS** discovers newly attached microphones. The full selected name appears
above the meter. Changing input stops capture; press START CHECK again.
A disconnected selected input never silently falls back to another microphone.
Bluetooth and desktop default inputs are not included.

USB MICROPHONE GAIN uses the device's reported capture range, displayed as a percentage.
**AUTO GAIN** replaces MICROPHONE BOOST when USB is selected; it is disabled when the
device does not expose that control. Turn it off to evaluate manual gain.
Devices without writable capture volume have disabled gain controls. Playback
and headphone mixer controls are never changed.

## Check a microphone

1. Connect a microphone compatible with the carrier jack. Start with **MICROPHONE GAIN
   0 dB** and **MICROPHONE BOOST OFF**, the working settings from this board's listening
   test. Existing hardware settings are read when there are no saved preferences.
2. Select **START CHECK** and speak at the usual distance. If radio playback is
   audible near the microphone, mute it to isolate your voice.
3. Use **− / +** to adjust analog gain one step at a time. Aim for normal speech
   peaks around −24 to −6 dBFS. The large bar shows peak level; the marker and
   AVERAGE number show RMS level. These are digital levels, not calibrated sound
   pressure measurements. Level alone cannot distinguish speech from hum.
4. If **CLIPPING** appears, reduce gain and keep boost off. The indicator holds
   briefly so short overloads are visible. A quiet microphone may need more gain;
   persistent hum or silence also warrants checking the microphone, plug and bias.
5. Select **STOP CHECK** or BACK when finished.

The first 250 ms of capture are excluded from the meter to avoid treating the
observed recording-start transient as sustained clipping. Capture is 48 kHz,
stereo S16_LE from the selected named ALSA device. USB uses `plughw` conversion
so mono devices can feed the same meter; the onboard codec also has a mono ADC.

## Settings and lifecycle

Gain and boost changes are verified against ALSA and saved to
`$XDG_CONFIG_HOME/ituner-sdr/microphone.json`, or
`~/.config/ituner-sdr/microphone.json` when XDG_CONFIG_HOME is unset. Saved settings
are applied when a check starts. Opening the page only reads availability and
settings; it does not begin microphone capture. No system-wide ALSA state save
is performed.

The level check keeps samples in memory; it does not save WAV files or transmit.
Enable **HEAR MYSELF** before START CHECK to hear the selected input through the
current audio output. Radio playback pauses for the test and resumes afterward.
Use headphones to avoid acoustic feedback. Output mute is respected. Monitoring
is off by default, is not persisted, and does not feed waterfall audio history.
STOP, BACK, Escape, navigation away, the
hardware power dialog and application shutdown release its capture process.
Gain changes can be made while checking. The device is released on capture error
or a two-second sample timeout, and the meter clears rather than showing stale
levels. A busy device produces an explicit message; stop another `arecord` or
capture application before retrying.

## Validation and scope

The implementation has automated coverage for calibrated levels, startup
transients, clipping hold, busy/ended/stalled capture, process cleanup, settings
readback and persistence, explicit capture initiation, side-aware controls, and
menu entrypoints. Native OpenGL previews cover stopped, live, clipping and
unavailable states in both sidebar positions.

Initial ES8316 implementation validation: **103 related tests passed locally**, including microphone,
SYSTEM layout, theme, audio, and power-control regressions. **16 controller tests
also passed on the CM5** with its installed Python runtime.

On 4 December 2026, the controller was staged separately in `/tmp` on the CM5
and verified with the actual ES8316 device: availability, live levels, stop,
restart and final process/thread cleanup. The receiver application remained
active with zero service restarts. This is controller hardware validation, not
deployment of the new UI or an end-to-end physical touchscreen acceptance test.

See [the UI/UX screen audit](microphone-ui-audit.md) for the placement rationale
and the distinction between local microphone input and receiver-only features.

## Deployment

Deployed to the CM5 on 4 December 2026 at 12:10 EET as working-tree changes
on base commit `0953ceacc25cd0e9914769d9df524badca0172c2`. The installed main UI
matched that base before replacement. The 37 focused local tests and 26 staged
CM5 microphone/UI tests passed before deployment.

Rollback files are under
`/var/backups/ituner-sdr/before-microphone-ui-20261204-101059`;
`/var/lib/ituner-sdr/local-ui-deployment.json` records the deployed hashes.
Post-restart checks confirmed active/running, `NRestarts=0`, a fresh
`/run/ituner-sdr/ready`, matching source hashes, and initialized audio, receiver,
Goodix touch and V4 controls. This V4 uses the `1-005d` touchscreen; the older
board's `0-005d` polling attribute is absent and was not installed or changed.
Physical interaction with the new MICROPHONE page remains a user acceptance check.

## USB validation — 7 December 2026

Connected C-Media USB Headphone Set (`0d8c:000c`): discovered as `Set:0`,
capture gain readback verified at step 1/16 (6%), automatic gain disabled,
and 40 live meter snapshots received around -38 dBFS peak. Capture released
after STOP. This verifies capture and level measurement, not voice quality.

## Low-latency monitoring

HEAR MYSELF bypasses the network radio jitter buffer. Capture requests 5 ms
periods and a 20 ms buffer; direct ALSA output requests 240-frame periods and a
960-frame buffer at 48 kHz. Actual device constraints can round these values.
The 50 ms level-meter window no longer delays playback. Pipe writes are
nonblocking and pending audio is bounded; a stalled output stops the check
rather than allowing an ever-growing echo. Radio playback buffering is unchanged.
These are buffer settings, not a measured microphone-to-speaker latency.

## Final USB/monitoring validation — 7 December 2026

- 60 focused tests passed on the CM5: controller, monitoring, microphone UI,
  SYSTEM navigation, and the existing audio test. The final shutdown-order and
  scheduling assertions were then checked by rerunning the 29 controller and
  monitoring tests; all passed.
- Native OpenGL fixtures verified full MICROPHONE labels, gain/monitor controls,
  and both sidebar positions. SYSTEM shows USB or MICROPHONE JACK as its subtitle.
- Live USB monitoring accepted 240-frame periods and 960-frame buffers on both
  capture and output at 48 kHz; a ten-second run had no capture/output failures.
  The meter's 50 ms window is separate from the monitoring path.
- Twelve final USB/jack switches passed (six normal, six with concurrent capture
  on the other card). Gain settings remained independent, capture children closed,
  output ownership was released, and original gains were retained. No underruns
  occurred in these repeat tests after fixing playback-before-capture shutdown
  ordering and applying the app's real-time audio scheduling priority.
- Deployed as working-tree changes on base `afd996c` to `192.168.86.32`. The final
  rollback backup is `/var/backups/ituner-sdr/before-microphone-switch-20261207-115534`.
  Verified file hashes, active/running service, fresh ready marker and zero
  automatic restarts. Earlier backups retain the USB, monitoring and latency steps.

These checks establish device access, controls, monitoring, and cleanup. They do
not measure acoustic end-to-end latency or certify voice quality for every USB
microphone. Bluetooth inputs remain outside the supported selection list.
