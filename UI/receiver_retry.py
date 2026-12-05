"""Bound automatic recovery for streaming receivers and their background clients."""

from collections import defaultdict, deque
from email.utils import parsedate_to_datetime
import json
from pathlib import Path
import threading
import time

from receiver_command_pacing import receiver_key


NETWORK_DELAYS = (5, 15, 40, 300, 1200, 3600, 10800)
BUSY_DELAYS = (60, 300, 1200, 3600, 10800)
HEALTHY_SECONDS = 60
DAILY_RETRIES = 10
DAY = 86400


class ReceiverBusyError(RuntimeError):
    pass


class ReceiverAccessError(RuntimeError):
    """The remote endpoint explicitly denied access or exhausted an allowance."""


class ReceiverTimeLimitError(ReceiverAccessError):
    pass


class ReceiverRateLimitError(ReceiverBusyError):
    def __init__(self, seconds):
        self.seconds = seconds
        super().__init__("Receiver rate limit (HTTP 429)")


def retry_after_seconds(value):
    try:
        return max(0, int(value))
    except (TypeError, ValueError):
        try:
            return max(0, parsedate_to_datetime(value).timestamp() - time.time())
        except (AttributeError, TypeError, ValueError, OverflowError):
            return 0


class RetryBudget:
    """Serialize reservations and honor remote holds across workers."""

    def __init__(self, path=None, wall_clock=time.time):
        self.lock = threading.Lock()
        self.attempts = defaultdict(deque)
        self.cooldowns = {}
        self.denials = {}
        self.path = path
        self.wall_clock = wall_clock
        if path is not None:
            try:
                value = json.loads(path.read_text())
                now = wall_clock()
                for key, times in value.items():
                    self.attempts[key].extend(sorted(t for t in times if now - DAY < t <= now))
            except (OSError, ValueError, TypeError, AttributeError):
                pass

    def _save(self, now):
        if self.path is None:
            return
        value = {key: [t for t in times if t > now - DAY] for key, times in self.attempts.items()}
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            pending = self.path.with_suffix(".tmp")
            pending.write_text(json.dumps({key: times for key, times in value.items() if times}))
            pending.replace(self.path)
        except OSError:
            # The in-process limit still applies on a read-only filesystem.
            pass

    def defer(self, key, seconds):
        with self.lock:
            self.cooldowns[key] = max(self.cooldowns.get(key, 0), time.monotonic() + seconds)

    def deny(self, key, error):
        with self.lock:
            self.denials[key] = (type(error), str(error))

    def check(self, key):
        with self.lock:
            denial = self.denials.get(key)
            delay = self.cooldowns.get(key, 0) - time.monotonic()
        if denial:
            error_type, message = denial
            raise error_type(message)
        if delay > 0:
            raise ReceiverRateLimitError(delay)

    def reserve(self, key, now):
        with self.lock:
            if key in self.denials:
                return None
            wall_now = self.wall_clock()
            attempts = self.attempts[key]
            while attempts and attempts[0] <= wall_now - DAY:
                attempts.popleft()
            remaining = max(
                self.cooldowns.get(key, 0) - now,
                attempts[0] + DAY - wall_now if len(attempts) >= DAILY_RETRIES else 0,
                attempts[-1] + NETWORK_DELAYS[0] - wall_now if attempts else 0,
            )
            if remaining > 0:
                return remaining
            attempts.append(wall_now)
            self._save(wall_now)
            return 0


BUDGET = RetryBudget(Path.home() / ".local/state/ituner-sdr/receiver-retries.json")


def check_upgrade_response(response, key):
    lines = response.split(b"\r\n")
    status = lines[0].split()
    if len(status) < 2:
        return
    code = status[1]
    if code == b"429":
        retry_after = next((line.partition(b":")[2].strip().decode("latin1")
                            for line in lines[1:] if line.partition(b":")[0].lower() == b"retry-after"), None)
        delay = max(60, retry_after_seconds(retry_after))
        BUDGET.defer(key, delay)
        raise ReceiverRateLimitError(delay)
    if code in (b"401", b"403"):
        error = ReceiverAccessError(f"Receiver denied access (HTTP {code.decode()})")
        BUDGET.deny(key, error)
        raise error


class ReceiverRetry:
    def __init__(self, budget=BUDGET):
        self.budget = budget
        self.failures = 0
        self.busy = False
        self.last_frame = self.healthy_since = None

    def opening(self):
        self.last_frame = self.healthy_since = None

    def received(self, now=None, max_gap=10):
        now = time.monotonic() if now is None else now
        if self.last_frame is None or now - self.last_frame > max_gap:
            self.healthy_since = now
        self.last_frame = now
        if self.failures and now - self.healthy_since >= HEALTHY_SECONDS:
            self.failures = 0
            self.busy = False

    def delay(self, error):
        if isinstance(error, ReceiverAccessError):
            return None
        self.failures += 1
        self.busy = self.busy or isinstance(error, ReceiverBusyError)
        schedule = BUSY_DELAYS if self.busy else NETWORK_DELAYS
        delay = schedule[min(self.failures, len(schedule)) - 1]
        return max(delay, error.seconds) if isinstance(error, ReceiverRateLimitError) else delay

    def wait(self, endpoint, error, stop_event, *, cancelled=None, on_wait=None, protocol="kiwi",
             minimum_delay=0):
        """Return true once one automatic reconnect has been reserved."""
        delay = self.delay(error) if error is not None else 0
        if delay is None:
            return False
        delay = max(delay, minimum_delay)
        key = receiver_key(endpoint, protocol)
        deadline = time.monotonic() + delay
        if on_wait:
            on_wait(delay)
        while not stop_event.is_set() and not (cancelled and cancelled()):
            now = time.monotonic()
            remaining = deadline - now
            if remaining <= 0:
                remaining = self.budget.reserve(key, now)
                if remaining is None:
                    return False
                if not remaining:
                    return True
                deadline = now + remaining
                if on_wait:
                    on_wait(remaining)
            stop_event.wait(min(remaining, 0.5) if cancelled else remaining)
        return False
