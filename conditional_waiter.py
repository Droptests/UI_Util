"""
Condition Waiter Utility Module
=================================

Provides a flexible and robust mechanism to wait for conditions to be met within a timeout period.
Supports configurable polling intervals, exponential backoff, stability requirements, and timeout handling.

Key Features:
-------------
- Configurable timeout and polling intervals
- Exponential backoff to reduce resource usage
- Stability duration requirement (condition must stay True)
- Exception handling with optional ignoring
- Custom timeout callbacks
- Immutable configuration via dataclass

Classes:
--------
- WaitSettings: Immutable configuration for wait behavior
- ConditionWaiter: Main waiter class that executes the wait logic
- TimeoutError: Custom exception raised on timeout

Factory Functions:
------------------
- fast_wait_settings(): Quick polling for responsive checks (default: 10s timeout)
- slow_wait_settings(): Slow polling for long processes (default: 300s timeout)
- stable_wait_settings(): Requires condition stability (default: 30s timeout, 2s stable)

Basic Usage:
------------
    # Simple wait with defaults (generic example)
    from condition_waiter import wait_for_condition

    success = wait_for_condition(lambda: element.is_visible())

    # Real example from DialogWindow page
    from testcases.festo_automation_suite.pages import DialogWindow

    dialog_window = DialogWindow(self.ranorex)
    settings = WaitSettings(timeout=60.0, poll_interval=1.0)
    waiter = ConditionWaiter(settings)
    success = waiter.wait(lambda: dialog_window.check_dialog_window_opens())

    # Using factory functions
    settings = fast_wait_settings(timeout=5.0)
    success = wait_for_condition(lambda: button.is_enabled(), settings)

    # Stable condition requirement
    settings = stable_wait_settings(stable_duration=3.0)
    success = wait_for_condition(lambda: sensor.reading > 100, settings)

Advanced Usage:
---------------
    # Raise exception on timeout
    settings = WaitSettings(timeout=30.0, raise_on_timeout=True)
    try:
        wait_for_condition(lambda: data_loaded(), settings)
    except TimeoutError:
        print("Data loading timed out")

    # Custom timeout callback
    def log_timeout():
        logging.error("Operation timed out - performing cleanup")

    settings = WaitSettings(timeout=60.0, on_timeout=log_timeout)
    wait_for_condition(lambda: task.done(), settings)

File maintainer: Ivo Ivanov (bg0vvbbb)
"""

import logging
import time
from dataclasses import dataclass
from time import monotonic
from typing import Callable, Optional


class TimeoutError(Exception):
    """Custom exception for timeout scenarios."""
    pass


@dataclass(frozen=True)
class WaitSettings:
    """Immutable configuration for waiting logic."""
    timeout: float = 30.0
    poll_interval: float = 0.5
    backoff: float = 1.0
    max_poll_interval: float = 2.0
    stable_duration: Optional[float] = None
    raise_on_timeout: bool = False
    ignore_exceptions: bool = True
    on_timeout: Optional[Callable[[], None]] = None

    def __post_init__(self):
        if self.timeout <= 0:
            raise ValueError("timeout must be positive")
        if self.poll_interval <= 0:
            raise ValueError("poll_interval must be positive")
        if self.backoff < 1.0:
            raise ValueError("backoff must be >= 1.0")
        if self.max_poll_interval < self.poll_interval:
            raise ValueError("max_poll_interval must be >= poll_interval")
        if self.stable_duration is not None and self.stable_duration < 0:
            raise ValueError("stable_duration must be non-negative")


class ConditionWaiter:
    """Waits for a condition to become True, with configurable behavior."""

    def __init__(self, config: WaitSettings):
        self.settings = config

    def wait(self, condition: Callable[[], bool]) -> bool:
        deadline = monotonic() + self.settings.timeout
        poll = self.settings.poll_interval
        stable_start = None

        while monotonic() < deadline:
            condition_met = self._safe_check(condition)
            stable_start = self._update_stable_start(condition_met, stable_start)

            if condition_met and self._is_stable(stable_start):
                return True

            time.sleep(poll)
            poll = min(poll * self.settings.backoff, self.settings.max_poll_interval)

        return self._handle_timeout()

    def _safe_check(self, condition: Callable[[], bool]) -> bool:
        try:
            return bool(condition())
        except Exception as exc:
            if self.settings.ignore_exceptions:
                logging.debug("Condition raised: %s", exc)
                return False
            raise

    def _update_stable_start(self, met: bool, current: Optional[float]) -> Optional[float]:
        if not met:
            return None
        if self.settings.stable_duration is None:
            return None
        return current if current is not None else monotonic()

    def _is_stable(self, stable_start: Optional[float]) -> bool:
        if self.settings.stable_duration is None:
            return True
        if stable_start is None:
            return False
        return (monotonic() - stable_start) >= self.settings.stable_duration

    def _handle_timeout(self) -> bool:
        if self.settings.on_timeout:
            try:
                self.settings.on_timeout()
            except Exception as exc:
                logging.debug("on_timeout callback raised: %s", exc)
        if self.settings.raise_on_timeout:
            raise TimeoutError(f"Condition not satisfied within {self.settings.timeout:.2f}s")
        return False


# Factory functions for common wait settings
def fast_wait_settings(timeout: float = 10.0) -> WaitSettings:
    """Settings for fast polling (responsive UI checks)."""
    return WaitSettings(timeout=timeout, poll_interval=0.1, backoff=1.2, max_poll_interval=1.0)


def slow_wait_settings(timeout: float = 300.0) -> WaitSettings:
    """Settings for slow polling (long-running processes)."""
    return WaitSettings(timeout=timeout, poll_interval=2.0, backoff=1.5, max_poll_interval=10.0)


def stable_wait_settings(timeout: float = 30.0, stable_duration: float = 2.0) -> WaitSettings:
    """Settings requiring stable condition for a duration."""
    return WaitSettings(
        timeout=timeout,
        poll_interval=0.5,
        backoff=1.0,
        max_poll_interval=2.0,
        stable_duration=stable_duration
    )


def wait_for_condition(
    condition: Callable[[], bool],
    settings: Optional[WaitSettings] = None
) -> bool:
    """Convenience function for waiting on a condition."""
    if settings is None:
        settings = WaitSettings()
    waiter = ConditionWaiter(settings)
    return waiter.wait(condition)
