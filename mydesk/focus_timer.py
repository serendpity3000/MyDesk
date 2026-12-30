from collections.abc import Callable
from enum import Enum, auto
from time import monotonic_ns


NANOSECONDS_PER_SECOND = 1_000_000_000
MAX_MINUTES = 1440


class Phase(Enum):
    STUDY = "Study"
    BREAK = "Break"

    @property
    def next(self) -> "Phase":
        return Phase.BREAK if self is Phase.STUDY else Phase.STUDY


class TimerState(Enum):
    READY = auto()
    RUNNING = auto()
    PAUSED = auto()
    COMPLETE = auto()


class FocusTimer:
    """A single study or break session, independent of Qt's refresh rate."""

    def __init__(self, clock: Callable[[], int] = monotonic_ns) -> None:
        self._clock = clock
        self.phase = Phase.STUDY
        self.state = TimerState.READY
        self._deadline = 0
        self.configure(25, 5)

    def configure(self, study: int, rest: int) -> None:
        if self.state is not TimerState.READY:
            raise ValueError("Reset the timer before changing durations.")
        for minutes in (study, rest):
            if type(minutes) is not int or not 1 <= minutes <= MAX_MINUTES:
                raise ValueError(f"Enter whole minutes from 1 to {MAX_MINUTES} for both sessions.")
        self.study_minutes = study
        self.break_minutes = rest
        self.reset()

    def reset(self) -> None:
        self.state = TimerState.READY
        self._deadline = 0
        minutes = self.study_minutes if self.phase is Phase.STUDY else self.break_minutes
        self._remaining = minutes * 60 * NANOSECONDS_PER_SECOND

    def restart_cycle(self) -> None:
        self.phase = Phase.STUDY
        self.reset()

    def skip_break(self) -> bool:
        if self.phase is not Phase.BREAK or self.state not in (TimerState.RUNNING, TimerState.PAUSED):
            return False
        self.restart_cycle()
        return True

    @property
    def remaining_seconds(self) -> int:
        # Round up only for display. A pause retains the exact fraction of a second.
        return (self._remaining + NANOSECONDS_PER_SECOND - 1) // NANOSECONDS_PER_SECOND

    def start(self) -> None:
        if self.state is TimerState.RUNNING:
            return
        if self.state is TimerState.COMPLETE:
            self.phase = self.phase.next
            self.reset()
        self._deadline = self._clock() + self._remaining
        self.state = TimerState.RUNNING

    def tick(self) -> bool:
        """Report completion only on the transition to COMPLETE."""
        if self.state is not TimerState.RUNNING:
            return False
        self._remaining = max(0, self._deadline - self._clock())
        if self._remaining:
            return False
        self.state = TimerState.COMPLETE
        return True

    def pause(self) -> bool:
        if self.state is not TimerState.RUNNING:
            return False
        if self.tick():
            return True
        self.state = TimerState.PAUSED
        return False
