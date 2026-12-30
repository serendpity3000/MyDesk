import unittest

from mydesk.focus_timer import FocusTimer, Phase, TimerState


class FocusTimerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.now = 0
        self.timer = FocusTimer(lambda: self.now)
        self.timer.configure(2, 1)

    def test_invalid_configuration_preserves_both_durations(self) -> None:
        for value in (0, -1, 1441, 0.5, "1", True, None):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    self.timer.configure(value, 3)
                with self.assertRaises(ValueError):
                    self.timer.configure(3, value)
        self.assertEqual(self.timer.remaining_seconds, 120)
        self.timer.start()
        self.now = 120_000_000_000
        self.timer.tick()
        self.timer.start()
        self.assertEqual(self.timer.remaining_seconds, 60)

    def test_delayed_updates_and_repeated_start_use_original_deadline(self) -> None:
        self.timer.start()
        self.now = 73_250_000_000
        self.timer.start()
        self.assertFalse(self.timer.tick())
        self.assertEqual(self.timer.remaining_seconds, 47)
        self.now = 119_999_999_999
        self.assertFalse(self.timer.tick())
        self.assertEqual(self.timer.remaining_seconds, 1)
        self.now += 1
        self.assertTrue(self.timer.tick())
        self.assertEqual(self.timer.remaining_seconds, 0)

    def test_pause_and_resume_retain_fractional_time(self) -> None:
        self.timer.start()
        self.now = 10_750_000_000
        self.assertFalse(self.timer.pause())
        self.assertEqual(self.timer.state, TimerState.PAUSED)
        self.now += 500_000_000_000
        self.assertFalse(self.timer.tick())
        self.assertEqual(self.timer.remaining_seconds, 110)
        self.timer.start()
        self.now += 109_249_999_999
        self.assertFalse(self.timer.tick())
        self.now += 1
        self.assertTrue(self.timer.tick())

    def test_configuration_is_locked_until_reset(self) -> None:
        self.timer.start()
        with self.assertRaises(ValueError):
            self.timer.configure(1, 3)
        self.now = 5_000_000_000
        self.timer.pause()
        with self.assertRaises(ValueError):
            self.timer.configure(1, 3)
        self.assertEqual(self.timer.remaining_seconds, 115)
        self.timer.reset()
        self.assertEqual(self.timer.remaining_seconds, 120)
        self.timer.configure(1440, 1)
        self.assertEqual(self.timer.remaining_seconds, 86400)

    def test_skip_only_applies_to_a_live_break_and_restart_uses_a_new_deadline(self) -> None:
        self.timer.start()
        self.assertFalse(self.timer.skip_break())
        self.now = 120_000_000_000
        self.assertTrue(self.timer.tick())
        self.timer.start()
        self.now += 30_000_000_000
        self.assertTrue(self.timer.skip_break())
        self.assertFalse(self.timer.skip_break())
        self.assertEqual(self.timer.phase, Phase.STUDY)
        self.assertEqual(self.timer.remaining_seconds, 120)
        self.timer.start()
        self.now += 30_000_000_000
        self.assertFalse(self.timer.tick())
        self.assertEqual(self.timer.remaining_seconds, 90)
        self.timer.pause()
        self.timer.restart_cycle()
        self.assertEqual(self.timer.state, TimerState.READY)
        self.assertEqual(self.timer.remaining_seconds, 120)
        self.now += 120_000_000_000
        self.assertFalse(self.timer.tick())

    def test_completion_once_and_explicit_next_session(self) -> None:
        self.timer.start()
        self.now = 300_000_000_000
        self.assertTrue(self.timer.pause())
        self.assertFalse(self.timer.pause())
        self.assertFalse(self.timer.tick())
        self.assertEqual(self.timer.phase, Phase.STUDY)
        self.assertEqual(self.timer.state, TimerState.COMPLETE)
        self.timer.start()
        self.assertEqual(self.timer.phase, Phase.BREAK)
        self.assertEqual(self.timer.remaining_seconds, 60)
        self.now += 10_000_000_000
        self.timer.reset()
        self.assertEqual(self.timer.phase, Phase.BREAK)
        self.assertEqual(self.timer.remaining_seconds, 60)
        self.timer.start()
        self.now += 60_000_000_000
        self.assertTrue(self.timer.tick())
        self.assertFalse(self.timer.tick())
        self.timer.start()
        self.assertEqual(self.timer.phase, Phase.STUDY)
        self.assertEqual(self.timer.remaining_seconds, 120)
