"""HTTP client and coordinator for the Windows quiet bridge."""
from __future__ import annotations

import asyncio
from dataclasses import dataclass, replace
from datetime import timedelta
import json
import logging
from typing import Any
from urllib.parse import urlencode

import aiohttp

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .const import (
    DEFAULT_TIMEOUT,
    DOMAIN,
    GUARD_PATH,
    IN_USE_REMINDER_PATH,
    MAX_GUARD_IDLE_SECONDS,
    SCHEDULED_ON_REMINDER_PATH,
    METRICS_PATH,
    MIN_GUARD_IDLE_SECONDS,
    PAIR_PATH,
    STATUS_PATH,
    TURN_OFF_PATH,
    TURN_ON_PATH,
)

_LOGGER = logging.getLogger(__name__)


class QuietBridgeError(Exception):
    """Raised when the bridge cannot be reached or answers unexpectedly."""


@dataclass(frozen=True, slots=True)
class QuietStatus:
    """Parsed answer of the bridge status endpoint."""

    quiet: bool
    raw: str
    metrics: dict[str, Any] | None = None


class QuietBridge:
    """Minimal async client for the Windows quiet-mode HTTP bridge."""

    def __init__(
        self, session: aiohttp.ClientSession, host: str, port: int
    ) -> None:
        """Store the session and the endpoint."""
        self._session = session
        self.host = host
        self.port = port
        self._timeout = aiohttp.ClientTimeout(total=DEFAULT_TIMEOUT)

    @property
    def base_url(self) -> str:
        """Return the base URL of the bridge."""
        return f"http://{self.host}:{self.port}"

    @property
    def endpoint_key(self) -> str:
        """Return a stable unique key for this bridge endpoint."""
        return f"{self.host}:{self.port}"

    async def _async_get(self, path: str) -> str:
        url = f"{self.base_url}{path}"
        try:
            async with self._session.get(url, timeout=self._timeout) as response:
                text = (await response.text()).strip()
                if response.status != 200:
                    raise QuietBridgeError(
                        f"{path} returned HTTP {response.status}: {text[:200]}"
                    )
                return text
        except asyncio.TimeoutError as err:
            raise QuietBridgeError(f"{url} timed out") from err
        except aiohttp.ClientError as err:
            raise QuietBridgeError(f"{url} failed: {err}") from err

    @staticmethod
    def _parse_status(text: str) -> QuietStatus:
        upper = text.upper()
        if "OFF" in upper:
            quiet = False
        elif "ON" in upper:
            quiet = True
        else:
            raise QuietBridgeError(f"unexpected status payload: {text[:120]!r}")
        return QuietStatus(quiet=quiet, raw=text)

    async def async_get_status(self) -> QuietStatus:
        """Return the current state reported by the bridge."""
        return self._parse_status(await self._async_get(STATUS_PATH))

    async def async_get_metrics(self) -> dict[str, Any]:
        """Return the read-only system metrics reported by the bridge."""
        return self._parse_metrics(await self._async_get(METRICS_PATH))

    @staticmethod
    def _parse_metrics(text: str) -> dict[str, Any]:
        try:
            data = json.loads(text)
        except ValueError as err:
            raise QuietBridgeError(f"invalid metrics payload: {text[:120]!r}") from err
        if not isinstance(data, dict):
            raise QuietBridgeError("invalid metrics payload: not a JSON object")
        if data.get("ok") is False:
            raise QuietBridgeError(f"bridge metrics error: {data.get('error')}")
        return data

    async def async_set_quiet(self, enable: bool) -> None:
        """Switch quiet mode on or off and verify the answer."""
        path = TURN_ON_PATH if enable else TURN_OFF_PATH
        expected = "QUIET ON" if enable else "QUIET OFF"
        text = (await self._async_get(path)).upper()
        # Accept only the bridge's complete success marker, not a failed
        # command that happens to begin with the state name.
        if not (text == expected or text.startswith(expected + " DONE AT ")):
            raise QuietBridgeError(f"bridge rejected {path}: {text[:200]}")

    @staticmethod
    def _parse_guard(text: str) -> dict[str, Any]:
        """Parse the JSON answer of the activity guard endpoint."""
        try:
            data = json.loads(text)
        except ValueError as err:
            raise QuietBridgeError(f"invalid guard payload: {text[:120]!r}") from err
        if not isinstance(data, dict):
            raise QuietBridgeError("invalid guard payload: not a JSON object")
        return data

    async def async_set_guard(
        self,
        *,
        enabled: bool | None = None,
        idle_seconds: int | None = None,
    ) -> dict[str, Any]:
        """Update the Windows activity guard and verify the echoed settings."""
        params: list[str] = []
        if enabled is not None:
            params.append("enabled=" + ("true" if enabled else "false"))
        if idle_seconds is not None:
            idle_seconds = int(idle_seconds)
            if not MIN_GUARD_IDLE_SECONDS <= idle_seconds <= MAX_GUARD_IDLE_SECONDS:
                raise QuietBridgeError(
                    "idle_seconds must be between "
                    f"{MIN_GUARD_IDLE_SECONDS} and {MAX_GUARD_IDLE_SECONDS}"
                )
            params.append(f"idle_seconds={idle_seconds}")
        path = GUARD_PATH + ("?" + "&".join(params) if params else "")
        data = self._parse_guard(await self._async_get(path))
        if enabled is not None and data.get("enabled") is not enabled:
            raise QuietBridgeError(
                f"guard setting was not accepted: wanted enabled={enabled}, got {data!r}"
            )
        if idle_seconds is not None and data.get("idle_resume_seconds") != idle_seconds:
            raise QuietBridgeError(
                f"guard setting was not accepted: wanted idle_seconds={idle_seconds}, got {data!r}"
            )
        return data

    async def async_set_pairing(self, settings_url: str) -> dict[str, Any]:
        """Ask the bridge to remember the popup link to this entry's settings."""
        query = urlencode({"settings_url": settings_url})
        data = self._parse_guard(await self._async_get(f"{PAIR_PATH}?{query}"))
        if data.get("ok") is not True or data.get("settings_url") != settings_url:
            raise QuietBridgeError(f"bridge did not accept pairing: {data!r}")
        return data

    async def async_notify_busy(self) -> dict[str, Any]:
        """Ask the bridge to show the local in-use schedule reminder."""
        data = self._parse_guard(await self._async_get(IN_USE_REMINDER_PATH))
        if (
            data.get("ok") is not True
            or data.get("accepted") is not True
            or data.get("reason") != "in_use"
        ):
            raise QuietBridgeError(f"bridge did not accept in-use reminder: {data!r}")
        return data

    async def async_notify_scheduled_on(self) -> dict[str, Any]:
        """Ask the bridge to confirm a real scheduled quiet-on with a local toast."""
        data = self._parse_guard(await self._async_get(SCHEDULED_ON_REMINDER_PATH))
        if (
            data.get("ok") is not True
            or data.get("accepted") is not True
            or data.get("reason") != "scheduled_on"
        ):
            raise QuietBridgeError(f"bridge did not accept quiet-on reminder: {data!r}")
        return data


class QuietCoordinator(DataUpdateCoordinator[QuietStatus]):
    """Poll the bridge for the current quiet-mode state and system metrics."""

    config_entry: ConfigEntry

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        bridge: QuietBridge,
        scan_interval: int,
    ) -> None:
        """Initialise the coordinator for one bridge."""
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=f"{DOMAIN} {bridge.endpoint_key}",
            update_interval=timedelta(seconds=scan_interval),
        )
        self.bridge = bridge
        # In-memory state for a scheduled start delayed while the PC is in use.
        self.scheduled_on_pending = False
        self.scheduled_on_busy_notified = False
        self.schedule_lock = asyncio.Lock()

    def cancel_scheduled_start(self) -> None:
        """Cancel a delayed start after a manual switch or the schedule end."""
        self.scheduled_on_pending = False
        self.scheduled_on_busy_notified = False

    async def _async_update_data(self) -> QuietStatus:
        try:
            status = await self.bridge.async_get_status()
        except QuietBridgeError as err:
            raise UpdateFailed(str(err)) from err
        try:
            metrics = await self.bridge.async_get_metrics()
        except QuietBridgeError as err:
            # An older bridge without /quiet/metrics must not break the switch.
            _LOGGER.debug("Metrics unavailable from %s: %s", self.bridge.endpoint_key, err)
            return status
        return replace(status, metrics=metrics)
