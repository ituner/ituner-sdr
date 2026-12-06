"""Idle AM carrier acquisition from uncoloured Kiwi RF waterfall rows."""
import math
import statistics
import struct
from collections import deque

AM_MODES = frozenset(('am', 'amn', 'amw'))
MIN_CARRIER_ZOOM = 6
FINE_CARRIER_ZOOM = 8
CARRIER_ESTIMATE_ROWS = 5
WIDE_CARRIER_RADIUS_HZ = 6000


def carrier_available(mode, receiver_type='kiwi'):
    return receiver_type == 'kiwi' and str(mode).lower() in AM_MODES


def rf_view_center_hz(requested_hz, bandwidth_hz, zoom):
    """Kiwi clamps its RF window at DC and the upper sampling-band edge."""
    half_span = bandwidth_hz / (2 ** zoom * 2)
    return max(half_span, min(bandwidth_hz-half_span, requested_hz))


def carrier_peak(rows, first_hz, bin_hz, target_hz, radius_hz, *,
                 wider_radius_hz=None, minimum_prominence=12):
    """Prefer a clear nearby carrier, falling back to a wider visible window."""
    if len(rows) < CARRIER_ESTIMATE_ROWS or bin_hz <= 0:
        return None
    size = len(rows[0])
    if size < 16 or any(len(row) != size for row in rows):
        return None
    values = [sum(column) / len(rows) for column in zip(*rows)]
    floor = statistics.median(values)
    row_floors = [statistics.median(row) + 10 for row in rows]
    search_radius = wider_radius_hz if wider_radius_hz is not None else radius_hz
    peaks = []
    nearby = []
    for i in range(4, size - 4):
        hz = first_hz + i * bin_hz
        distance = abs(hz - target_hz)
        if distance > search_radius:
            continue
        p = values[i]
        if p < floor + minimum_prominence or p <= values[i-1] or p < values[i+1]:
            continue
        # A carrier is a narrow line above its neighbouring modulation.
        shoulders = max(statistics.mean(values[i-4:i-2]),
                        statistics.mean(values[i+3:i+5]))
        if p - shoulders < minimum_prominence - 4 or p - max(values[i-2], values[i+2]) < 6:
            continue
        if sum(max(row[i-1:i+2]) >= row_floor
               for row, row_floor in zip(rows, row_floors)) < len(rows) - 1:
            continue
        peaks.append((p, i))
        if distance <= radius_hz:
            nearby.append((p, i))
    peaks = nearby or peaks
    if not peaks:
        return None
    peaks.sort(reverse=True)
    power, index = peaks[0]
    if any(power - p < 6 and abs(i-index) > 3 for p, i in peaks[1:]):
        return None
    left, middle, right = values[index-1:index+2]
    denominator = left - 2 * middle + right
    offset = (0.5 * (left-right) / denominator) if denominator < -0.01 else 0
    return first_hz + (index + max(-0.5, min(0.5, offset))) * bin_hz


class CarrierSearch:
    """Estimate a carrier from the rows already arriving for the live view."""
    def __init__(self):
        self.status = ''
        self.until = 0.0
        self.active = False
        self.rows = []
        self.context = None
        self.result_hz = None
        self.last_sequence = None
        self.geometry = None
        self.bin_hz = 0.0
        self.estimates = deque(maxlen=3)
        self.refine_until = None

    def start(self, frequency_khz, width_hz, context, now):
        self.__init__()
        self.context = context
        self.active = True
        self.status = 'TUNING…'
        # Bound analysis on quiet bands while the live feed continues.
        self.deadline = now + 4.0
        self.target_hz = frequency_khz * 1000
        self.radius_hz = min(2500, max(1000, abs(width_hz) / 2))

    def finish(self, status, now):
        self.active = False
        self.status = status
        self.until = now + 2.5
        if not status:
            self.result_hz = None

    def poll(self, context, now):
        if context != self.context:
            self.finish('', now)
        elif self.active and (now >= self.deadline or
                              (self.refine_until is not None and now >= self.refine_until)):
            self.finish('READY' if self.result_hz is not None else 'NO CARRIER', now)
        return self.active

    @property
    def approximate(self):
        return self.geometry is not None and self.geometry[1] < FINE_CARRIER_ZOOM

    def feed(self, message, bandwidth_hz, zoom_max, source_zoom, source_center_khz, now):
        if not self.active or len(message) != 1040 or message[:3] != b'W/F':
            return None
        start, zoom_flags, sequence = struct.unpack_from('<III', message, 4)
        zoom, flags = zoom_flags & 0xffff, zoom_flags >> 16
        if flags & 3 or zoom != source_zoom or not MIN_CARRIER_ZOOM <= zoom <= zoom_max:
            return None
        if self.last_sequence is not None and not 0 < ((sequence-self.last_sequence) & 0xffffffff) < 0x80000000:
            return None
        first_hz = start * bandwidth_hz / (1024 * 2**zoom_max)
        bin_hz = bandwidth_hz / (1024 * 2**zoom)
        center_hz = first_hz + bin_hz * 512
        # Server pan is quantized to its native start-bin grid. Queued rows
        # from the old view must never be measured against our new frequency.
        expected_center_hz = rf_view_center_hz(source_center_khz * 1000, bandwidth_hz, zoom)
        if abs(center_hz-expected_center_hz) > max(2 * bin_hz, 3):
            return None
        geometry = start, zoom
        if geometry != self.geometry:
            self.rows.clear()
            self.estimates.clear()
            self.result_hz = None
            self.refine_until = None
            self.geometry = geometry
        self.last_sequence = sequence
        self.bin_hz = bin_hz
        self.rows.append(message[16:])
        if len(self.rows) < CARRIER_ESTIMATE_ROWS:
            return None
        candidate = carrier_peak(
            self.rows, first_hz, bin_hz, self.target_hz, self.radius_hz,
            wider_radius_hz=WIDE_CARRIER_RADIUS_HZ,
            minimum_prominence=18 if self.approximate else 12,
        )
        self.rows.clear()
        if candidate is None or not math.isfinite(candidate):
            self.result_hz = None
            self.estimates.clear()
            return None
        # Independent five-row estimates avoid treating overlapping windows
        # as extra evidence. Keep separate carriers out of the same average.
        tolerance = max(1.0, bin_hz * 0.5)
        if self.estimates and abs(candidate - self.estimates[-1]) > 2 * tolerance:
            self.estimates.clear()
            self.result_hz = None
        self.estimates.append(candidate)
        required_estimates = 3 if self.approximate else 2 if abs(candidate - self.target_hz) > self.radius_hz else 1
        recent = list(self.estimates)[-required_estimates:]
        if len(recent) < required_estimates or max(recent) - min(recent) > tolerance:
            self.result_hz = None
            return None
        resolution_hz = 100 if self.approximate else 1
        self.result_hz = round(statistics.median(self.estimates) / resolution_hz) * resolution_hz
        self.status = 'READY'
        if self.refine_until is None:
            self.refine_until = now + 2.0
        if len(self.estimates) == 3 and max(self.estimates)-min(self.estimates) <= tolerance:
            self.finish('READY', now)
        return self.result_hz / 1000
