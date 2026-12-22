"""Constants for the Windows Quiet Mode integration."""
from __future__ import annotations

from typing import Final

DOMAIN: Final = "windows_quiet"

CONF_HOST: Final = "host"
CONF_PORT: Final = "port"
CONF_SCAN_INTERVAL: Final = "scan_interval"
CONF_SCHEDULE_ENABLED: Final = "schedule_enabled"
CONF_SCHEDULE_START: Final = "schedule_start"
CONF_SCHEDULE_END: Final = "schedule_end"

DEFAULT_PORT: Final = 8765
DEFAULT_SCAN_INTERVAL: Final = 30
DEFAULT_SCHEDULE_ENABLED: Final = False
DEFAULT_SCHEDULE_START: Final = "23:00:00"
DEFAULT_SCHEDULE_END: Final = "08:00:00"
MIN_SCAN_INTERVAL: Final = 5
MAX_SCAN_INTERVAL: Final = 3600
DEFAULT_TIMEOUT: Final = 10

MANUFACTURER: Final = "Windows Quiet Mode"
MODEL: Final = "PowerShell bridge (powercfg + audio)"

STATUS_PATH: Final = "/quiet/status"
METRICS_PATH: Final = "/quiet/metrics"
TURN_ON_PATH: Final = "/quiet/on"
TURN_OFF_PATH: Final = "/quiet/off"
GUARD_PATH: Final = "/quiet/guard"
PAIR_PATH: Final = "/quiet/pair"
IN_USE_REMINDER_PATH: Final = "/quiet/remind?reason=in_use"
SCHEDULED_ON_REMINDER_PATH: Final = "/quiet/remind?reason=scheduled_on"

DEFAULT_GUARD_IDLE_SECONDS: Final = 120
MIN_GUARD_IDLE_SECONDS: Final = 15
MAX_GUARD_IDLE_SECONDS: Final = 3600
