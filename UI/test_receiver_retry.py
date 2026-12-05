from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import receiver_retry as policy


class ReceiverRetryTests(unittest.TestCase):
    def test_brief_streams_do_not_reset_busy_backoff(self):
        retry = policy.ReceiverRetry(policy.RetryBudget())
        error = policy.ReceiverBusyError("busy")
        for start, delay in ((0, 60), (80, 300), (400, 1200)):
            retry.opening()
            retry.received(start)
            retry.received(start + 9)
            self.assertEqual(retry.delay(error), delay)
        retry.opening()
        for second in range(500, 561):
            retry.received(second)
        self.assertEqual(retry.delay(OSError("link down")), 5)

    def test_network_delays_slow_to_one_attempt_per_three_hours(self):
        retry = policy.ReceiverRetry()
        self.assertEqual([retry.delay(OSError()) for _ in range(8)],
                         [5, 15, 40, 300, 1200, 3600, 10800, 10800])

    def test_rolling_budget_survives_restart_and_is_shared(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "retries.json"
            wall_now = 1000
            budget = policy.RetryBudget(path, lambda: wall_now)
            for attempt in range(10):
                wall_now = 1000 + 10 * attempt
                self.assertEqual(budget.reserve("receiver", wall_now), 0)
            self.assertGreater(budget.reserve("receiver", wall_now), 80000)
            restored = policy.RetryBudget(path, lambda: wall_now)
            self.assertGreater(restored.reserve("receiver", wall_now), 80000)
            self.assertEqual(restored.reserve("another receiver", wall_now), 0)
            wall_now = 1000 + policy.DAY
            self.assertEqual(restored.reserve("receiver", wall_now), 0)

    def test_proxy_cooldown_and_terminal_denial(self):
        budget = policy.RetryBudget()
        with patch.object(policy, "BUDGET", budget), patch.object(policy.time, "monotonic", return_value=100):
            with self.assertRaises(policy.ReceiverRateLimitError) as caught:
                policy.check_upgrade_response(b"HTTP/1.1 429 Too Many Requests\r\nRetry-After: 300\r\n\r\n", "receiver")
            self.assertEqual(caught.exception.seconds, 300)
            self.assertEqual(budget.reserve("receiver", 100), 300)
            with self.assertRaises(policy.ReceiverAccessError):
                policy.check_upgrade_response(b"HTTP/1.1 403 Forbidden\r\n\r\n", "receiver")
            self.assertIsNone(budget.reserve("receiver", 100))
