# Waterfall contrast

Display uses compact half-row Spectrum and Waterfall cycle buttons, with
Speed and Reset on the next row. Advanced sits directly above Back. Spectrum and Waterfall each cycle
OFF → ON (manual) → ON (AUTO) → OFF. Waterfall OFF only hides the main image:
reception, listening, row collection and background scans continue. Speed
cycles Slow, Medium and Fast. Waterfall visibility and the explicit contrast
mode are saved across restarts; old settings default to visible Auto.

The three waterfall color presets sit below the level sliders on the main
page, using Audio’s 64 px squares and 16 px gaps. STD (Standard, formerly
Classic), Kiwi and GQRX keep their existing saved palette identities. The top
four controls also use 16 px gaps. Advanced holds Themes and Readout Position. The
last option moves the frequency readout and meter left, middle or right;
it does not move the tuned station within the RF view. Back returns to the
main Display page before closing the drawer.

Auto measures the visible window's noise and upper signal levels, seeds the
range from the first row and smooths subsequent adjustments. Panning, tuning,
zooming or changing receiver starts a fresh measurement. Local magnification
estimates contrast from the visible slice of the source FFT, excluding signals
outside the view. Main Kiwi, OpenWebRX, FM-DX audio FFT, USB and Smart Scan use
the same contrast rule with independent ranges for their current views.

Manual starts from the live range and holds fixed floor and ceiling settings.
In Auto, both sliders show the actual live levels with AUTO labels and are
dimmed, read-only instruments. Select Waterfall ON (manual) to edit them.
Returning to Auto clears the previous estimate and seeds from the next row.
Both slider scales stay fixed. Dragging one edge clamps at the 30-unit minimum
contrast gap without pushing the other edge or moving its thumb. Choosing another color palette
preserves the contrast mode; Reset Display returns to Auto. The spectrum's
existing Auto control remains independent of the waterfall mode.

The range estimation changes display mapping, not receiver tuning. There are
no new network connections or speech models. Existing waterfall history is retained while newly arriving rows use the
selected settings; hiding the image does not discard its rows.

## Five-minute scrollback

On HOME, tap HISTORY or swipe vertically on the waterfall to open the timeline.
Tap or drag the timeline to select a time, from five minutes ago to Live. The
highlighted segment shows how much history has accumulated. LIVE displays how
far back you are. Tap it to close the timeline and return to current reception.
A horizontal drag on the waterfall returns to live tuning. To resize the
spectrum on the LCD, start a hold-and-drag in the spectrum pane or at its lower
edge with the timeline closed.
TUNE and SCAN stay in place with disabled styling while reviewing history or
when unavailable; touching a disabled action does not tune or start a scan.
Turn Zoom to magnify the recorded frequency span while keeping the selected
time and the live receiver tuning. Zoom and the frequency ruler return to the
live view with the LIVE button. Magnification uses the bins already captured.
Tap PLAY AUDIO to hear the selected time. The waterfall advances with the audio
and both return to live at the end of the selection. STOP AUDIO pauses the review
at its current time and returns the speaker to live reception. Scrubbing stops
replay so you can select a different time. Live reception keeps filling both
buffers using the existing audio and waterfall connections. After five seconds
without interaction or active replay, a historical view returns to Live.

History is RAM-only and expires after five minutes. Changing receiver, pausing
the stream or restarting starts a new history. Each captured row retains its frequency
mapping and original palette. The buffer stores one byte per column at up to
30 distinct rows/second; repeated presentation rows are not duplicated. At
1,280 columns the maximum pixel payload is about 11.5 MB, plus row metadata.
Slower sources retain fewer rows. Audio history records the PCM sent to the
main speaker output with its local playback timestamp. Five minutes of 12 kHz
mono audio take about 7.2 MB plus metadata. Playback is available for times
where both a waterfall row and audio are retained.

The live GPU texture stays small. A separate viewport texture is allocated only
when reviewing history. Small forward steps upload just the new rows, while
larger seeks, expiry and resizing can rebuild the viewport. Incoming live rows
do not move an anchored view. Drag uploads are capped at 30 Hz. Hidden waterfall views continue collecting rows when the
source supplies them; sources suspended by a full-screen workspace have gaps.

## Adaptive row playback

The native waterfall measures how many rows reach its display queue over time
and paces playback to that rate. Speed presets seed startup; a slow or busy
receiver no longer has to satisfy a fixed 23-row-per-second playback clock.
A small jitter reserve smooths network batches, and the estimate follows
changes in reception rate. Real pauses remain visible; no synthetic reception
rows are inserted. At most two rows are displayed per render when catching up.

Each receiver has independent pacing. Changing receiver or RF view starts a
fresh estimate; palette changes preserve it. Speed changes begin measuring
again using the new preset. This affects display scheduling only; the audio
pipeline and the server's requested waterfall speed are unchanged. A bounded
diagnostic line reports measured rate, preset, queue depth and underruns about
once every 30 seconds while the waterfall is updating.
