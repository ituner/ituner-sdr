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

On HOME, tap LIVE or swipe up on the live waterfall to enter review. Both work
with the sidebar shown or hidden. The HISTORY label shows the selected row's
age. Keep swiping on the waterfall for fine scrolling. Swipe up for older rows
and down for newer ones. For a larger jump,
tap or drag the tall timeline along the right edge. LIVE is at the top and five
minutes ago is at the bottom. The highlighted part of the track shows how much
history has accumulated.

Tap LIVE on the timeline or drag the thumb to LIVE and release to resume the
live waterfall and its tuning controls. History stays open while you browse.
The ruler follows the RF span of the selected waterfall row. Zoom magnifies
that span, and the spectrum above it shows the current live signal on the same
frequency axis. To resize the spectrum on the LCD, return to Live, hold a finger
still on either plot for a moment, then drag vertically.

Tap a time or lift your finger after dragging to hear the selected moment and
advance the waterfall with it. The timeline shows REPLAY while recorded audio
is playing. Tap its LIVE endpoint to return to live audio and waterfall.
For Kiwi, RECORDED TUNE shows the frequency associated with that audio. When
the frequency is unavailable, WATERFALL CENTER identifies the center of the
recorded RF span. Playback contains the audio heard at the time, so adjacent
signals visible in the waterfall have no separate audio to tune.
At the end of replay the speaker returns to live sound and the waterfall stays
in History. Live reception keeps filling both buffers using the existing audio
and waterfall connections.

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
