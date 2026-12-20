"""Pure helpers for the integration's daily quiet schedule."""
from __future__ import annotations

from datetime import time
import math
import re
from typing import Any

_CLOCK = re.compile(r"^([01][0-9]|2[0-3]):([0-5][0-9])(?::([0-5][0-9]))?$")


def parse_clock(value: Any) -> time:
    """Parse the HH:MM or HH:MM:SS string produced by a time selector."""
    if isinstance(value, time):
        return value
    if not isinstance(value, str):
        raise ValueError("time must be an HH:MM or HH:MM:SS string")
    match = _CLOCK.fullmatch(value.strip())
    if match is None:
        raise ValueError("time must use 24-hour HH:MM or HH:MM:SS format")
    hour, minute, second = match.groups()
    return time(int(hour), int(minute), int(second or 0))


def normalize_schedule(start: Any, end: Any) -> tuple[str, str]:
    """Return canonical clock strings and reject an empty day window."""
    start_time = parse_clock(start)
    end_time = parse_clock(end)
    if start_time == end_time:
        raise ValueError("schedule start and end must be different")
    return start_time.strftime("%H:%M:%S"), end_time.strftime("%H:%M:%S")


def quiet_start_status(metrics: Any) -> str:
    """Classify scheduled-start activity as idle, active, or unavailable."""
    if not isinstance(metrics, dict):
        return "unavailable"
    if metrics.get("activity_guard_alive") is not True:
        return "unavailable"
    idle = metrics.get("user_idle_seconds")
    threshold = metrics.get("activity_guard_idle_seconds")
    if isinstance(idle, bool) or isinstance(threshold, bool):
        return "unavailable"
    if not isinstance(idle, (int, float)) or not isinstance(threshold, (int, float)):
        return "unavailable"
    if not (math.isfinite(idle) and math.isfinite(threshold)):
        return "unavailable"
    if idle < 0 or threshold <= 0:
        return "unavailable"
    return "idle" if idle >= threshold else "active"


def quiet_start_allowed(metrics: Any) -> bool:
    """Return True only when fresh, valid activity data proves the PC is idle."""
    return quiet_start_status(metrics) == "idle"
