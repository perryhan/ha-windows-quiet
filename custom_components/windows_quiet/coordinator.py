"""HTTP client and coordinator for the Windows quiet bridge."""
from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import timedelta
import logging

import aiohttp

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .const import (
    DEFAULT_TIMEOUT,
    DOMAIN,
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

    async def async_set_quiet(self, enable: bool) -> None:
        """Switch quiet mode on or off and verify the answer."""
        path = TURN_ON_PATH if enable else TURN_OFF_PATH
        expected = "QUIET ON" if enable else "QUIET OFF"
        text = (await self._async_get(path)).upper()
        if expected not in text:
            raise QuietBridgeError(f"bridge rejected {path}: {text[:200]}")


class QuietCoordinator(DataUpdateCoordinator[QuietStatus]):
    """Poll the bridge for the current quiet-mode state."""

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

    async def _async_update_data(self) -> QuietStatus:
        try:
            return await self.bridge.async_get_status()
        except QuietBridgeError as err:
            raise UpdateFailed(str(err)) from err
