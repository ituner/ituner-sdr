# Prepared AM auto-tune

For a connected Kiwi receiver in AM, AMN or AMW, acquisition begins after
300 ms of tuning inactivity. No frequency change occurs until the operator
presses AUTO TUNE / READY. The button stays hidden without a reliable result.
It remains visible when ready, independently of the normal controls fade.

The detector reads the same rows that feed the live waterfall and spectrum.
At native zoom 11 or higher, a group of five rows can produce an estimate.
The first valid estimate enables the button while refinement continues. The
measurement ends when three independent estimates agree within half a bin
(at least 1 Hz), two seconds after the first estimate, or at the four-second
limit. Audio, waterfall and spectrum continue throughout. Availability at high
zoom depends on the receiver's native zoom cap.

A tuning/view change, held tuning gesture, mode/filter change, receiver change,
pause, disconnect or another tool taking audio invalidates the result. A failed
attempt is not continuously retried at the same view. A cached successful
measurement is retained for that unchanged tuning context; it is not continuous
carrier tracking. Once applied, the button stays hidden until another change.

The detector rejects noise, broad peaks and similarly strong competing carriers.
The applied correction preserves passband cuts, display zoom and waterfall
center. Frequency is rounded to 1 Hz; accuracy is limited by signal quality,
receiver calibration and its available RF resolution.
