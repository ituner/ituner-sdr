# Prepared AM auto-tune

For a connected Kiwi receiver in AM, AMN or AMW, acquisition begins after
300 ms of tuning inactivity. **TUNE** shows the proposed frequency in kHz.
Press it to apply the displayed result.

The detector reads the same rows that feed the live waterfall and spectrum.
At native zoom 6 or higher, a group of five rows can produce an estimate. A
clear carrier in the nearer window is preferred. That window extends at least
1 kHz either side of the dial and up to 2.5 kHz for wider passbands. When it
contains no qualifying peak, the detector checks up to 6 kHz either side, within
the captured RF bins. Two independent estimates must agree before a wider
result is offered. At zoom 6 and 7 the detector requires stronger prominence and
three agreeing estimates. The button marks these coarse suggestions with a
tilde and rounds them to 100 Hz. The first valid nearer estimate at zoom 8 or
higher can enable the button while refinement continues. The measurement ends
when three independent estimates agree within half a bin
(at least 1 Hz), two seconds after the first estimate, or at the four-second
limit. Audio, waterfall and spectrum continue throughout. Availability at high
zoom depends on the receiver's native zoom cap. The wider supported views
produce coarser corrections because each waterfall bin spans more RF bandwidth.

A tuning/view change, held tuning gesture, mode/filter change, receiver change,
pause, disconnect or another tool taking audio invalidates the result. A failed
attempt is not continuously retried at the same view. A cached successful
measurement is retained for that unchanged tuning context; it is not continuous
carrier tracking. Once applied, the button stays hidden until another change.

The detector rejects noise, broad peaks and similarly strong competing carriers.
The applied correction preserves passband cuts, display zoom and waterfall
center. Finer estimates are rounded to 1 Hz. Accuracy is limited by signal
quality, receiver calibration and the available RF resolution.
