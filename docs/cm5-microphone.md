# CM5 microphone settings and level check

Open **SYSTEM → MIC**, or **TOOLS → MIC CHECK** (the APPS diagnostics page).
Both entries open the same settings. BACK returns to the page that opened MIC.

The supported input is the CM5 carrier's ES8316 analog microphone jack. USB
microphones, Bluetooth headsets and desktop default inputs are not selected
automatically. This page does not change receiver audio, captions, decoders,
or the physical PTT assignment.

## Check a microphone

1. Connect a microphone compatible with the carrier jack. Start with **MIC GAIN
   0 dB** and **MIC BOOST OFF**, the working settings from this board's listening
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
stereo S16_LE from the named `CM5ES8316` ALSA device; the codec's analog ADC is
mono even though capture uses two PCM channels.

## Settings and lifecycle

Gain and boost changes are verified against ALSA and saved to
`$XDG_CONFIG_HOME/ituner-sdr/microphone.json`, or
`~/.config/ituner-sdr/microphone.json` when XDG_CONFIG_HOME is unset. Saved settings
are applied when a check starts. Opening the page only reads availability and
settings; it does not begin microphone capture. No system-wide ALSA state save
is performed.

The level check keeps samples in memory; it does not save WAV files, monitor
through the speakers, or transmit. STOP, BACK, Escape, navigation away, the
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

Final validation: **103 related tests passed locally**, including microphone,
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
Physical interaction with the new MIC page remains a user acceptance check.
