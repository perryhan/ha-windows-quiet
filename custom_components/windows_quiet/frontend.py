"""Serve the dashboard card that ships with this integration."""
from __future__ import annotations

import logging
from pathlib import Path

from homeassistant.components.frontend import add_extra_js_url
from homeassistant.components.http import StaticPathConfig
from homeassistant.core import HomeAssistant

from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)

URL_PATH = f"/{DOMAIN}"
CARD_FILE = "quiet-card.js"
CARD_VERSION = "1"
_REGISTERED_KEY = f"{DOMAIN}_frontend_registered"


async def async_register_frontend(hass: HomeAssistant) -> None:
    """Expose the bundled card and load it on every dashboard."""
    if hass.data.get(_REGISTERED_KEY):
        return
    if "frontend" not in hass.config.components:
        _LOGGER.debug("Frontend component not loaded, skipping card registration")
        return
    if "http" not in hass.config.components:
        _LOGGER.debug("HTTP component not loaded, skipping card registration")
        return

    card_dir = Path(__file__).parent / "frontend"
    try:
        await hass.http.async_register_static_paths(
            [
                StaticPathConfig(
                    url_path=URL_PATH,
                    path=str(card_dir),
                    cache_headers=False,
                )
            ]
        )
    except RuntimeError:
        _LOGGER.debug("Static path %s already registered", URL_PATH)

    add_extra_js_url(hass, f"{URL_PATH}/{CARD_FILE}?v={CARD_VERSION}")
    hass.data[_REGISTERED_KEY] = True
