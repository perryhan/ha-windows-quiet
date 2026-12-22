"""Release-contract tests for windows_quiet. Standard library only.

These tests execute the real coordinator and entity classes against small
Home Assistant/aiohttp stubs. They do not replace a real HA install smoke test.
"""
from __future__ import annotations

import asyncio
from dataclasses import dataclass
import importlib
from importlib.machinery import SourceFileLoader
import importlib.util
import hashlib
import io
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import types
from typing import Generic, TypeVar
import unittest
from unittest.mock import patch
import zipfile
from urllib.parse import parse_qs, urlsplit

REPO = Path(__file__).resolve().parents[1]
PKG = REPO / "custom_components" / "windows_quiet"


def _module(name, **attrs):
    mod = types.ModuleType(name)
    for key, value in attrs.items():
        setattr(mod, key, value)
    sys.modules[name] = mod
    return mod


T = TypeVar("T")


class _FakeCoordinatorBase(Generic[T]):
    def __init__(self, hass, logger, *, config_entry=None, name=None, update_interval=None):
        self.hass = hass
        self.config_entry = config_entry
        self.name = name
        self.update_interval = update_interval
        self.refreshes = 0

    async def async_request_refresh(self):
        self.refreshes += 1


class _CoordinatorEntity(Generic[T]):
    def __init__(self, coordinator):
        self.coordinator = coordinator

    @property
    def available(self):
        return True


@dataclass(frozen=True, kw_only=True)
class _SensorDescription:
    key: str | None = None
    translation_key: str | None = None
    icon: str | None = None
    native_unit_of_measurement: str | None = None
    state_class: object = None
    suggested_display_precision: int | None = None


class _Indicator:
    pass


def _install_stubs():
    mod = _module("aiohttp")
    mod.ClientTimeout = lambda total: types.SimpleNamespace(total=total)
    mod.ClientError = type("ClientError", (Exception,), {})
    mod = _module("voluptuous", Schema=lambda value: value)
    mod = _module("homeassistant")
    mod.HomeAssistant = type("HomeAssistant", (), {})
    mod = _module("homeassistant.config_entries")
    mod.ConfigEntry = type("ConfigEntry", (), {"__class_getitem__": classmethod(lambda cls, item: cls)})
    mod.ConfigFlow = type("ConfigFlow", (), {})
    mod.ConfigFlowResult = dict
    mod.OptionsFlow = type("OptionsFlow", (), {})
    _module("homeassistant.core", HomeAssistant=sys.modules["homeassistant"].HomeAssistant, callback=lambda f: f)
    exc = _module("homeassistant.exceptions")
    exc.HomeAssistantError = type("HomeAssistantError", (Exception,), {})
    _module("homeassistant.const", PERCENTAGE="%", UnitOfTime=types.SimpleNamespace(SECONDS="s"), Platform=types.SimpleNamespace(SWITCH="switch", SENSOR="sensor", NUMBER="number"))
    helpers = _module("homeassistant.helpers")
    helpers.__path__ = []
    _module(
        "homeassistant.helpers.device_registry",
        DeviceInfo=lambda **kwargs: kwargs,
    )
    _module(
        "homeassistant.helpers.update_coordinator",
        DataUpdateCoordinator=_FakeCoordinatorBase,
        CoordinatorEntity=_CoordinatorEntity,
        UpdateFailed=type("UpdateFailed", (Exception,), {}),
    )
    _module("homeassistant.helpers.entity_platform", AddEntitiesCallback=object)
    _module(
        "homeassistant.helpers.aiohttp_client",
        async_get_clientsession=lambda hass: None,
    )
    registry = types.SimpleNamespace(async_get_entity_id=lambda *args: None)
    entity_registry = _module("homeassistant.helpers.entity_registry", async_get=lambda hass: registry)
    # Each popup-pairing test sets the registry/get_url stubs explicitly.
    _module("homeassistant.helpers.network", get_url=lambda hass: "http://ha.example:8123/")
    helpers.entity_registry = entity_registry
    helpers.network = sys.modules["homeassistant.helpers.network"]
    _module("homeassistant.components")
    _module("homeassistant.components.frontend", add_extra_js_url=lambda hass, url: None)
    _module("homeassistant.components.http", StaticPathConfig=lambda **kwargs: kwargs)
    comp = _module("homeassistant.components.switch", SwitchEntity=type("SwitchEntity", (), {}))
    _module(
        "homeassistant.components.number",
        NumberEntity=type("NumberEntity", (), {}),
        NumberMode=types.SimpleNamespace(BOX="box"),
    )
    _module(
        "homeassistant.components.sensor",
        SensorEntity=type("SensorEntity", (), {}),
        SensorEntityDescription=_SensorDescription,
        SensorStateClass=types.SimpleNamespace(MEASUREMENT="measurement"),
    )
    event = _module("homeassistant.helpers.event")
    event.async_track_time_change = lambda hass, action, **kwargs: (lambda: None)
    event.async_track_time_interval = lambda hass, action, interval: (lambda: None)
    helpers.event = event
    selector = _module("homeassistant.helpers.selector")
    selector.TimeSelector = lambda: "time_selector"
    helpers.selector = selector
    # Execute the real modules without executing the Home Assistant setup entrypoint.
    package = _module("windows_quiet")
    package.__path__ = [str(PKG)]
    package.QuietConfigEntry = object


_install_stubs()
coordinator = importlib.import_module("windows_quiet.coordinator")
switch = importlib.import_module("windows_quiet.switch")
sensor = importlib.import_module("windows_quiet.sensor")
number = importlib.import_module("windows_quiet.number")
QuietBridge = coordinator.QuietBridge
QuietBridgeError = coordinator.QuietBridgeError
QuietStatus = coordinator.QuietStatus
QuietCoordinator = coordinator.QuietCoordinator
HomeAssistantError = sys.modules["homeassistant.exceptions"].HomeAssistantError
UpdateFailed = sys.modules["homeassistant.helpers.update_coordinator"].UpdateFailed


class FakeResponse:
    def __init__(self, body="", status=200, text_error=None):
        self.body = body
        self.status = status
        self.text_error = text_error

    async def text(self):
        if self.text_error is not None:
            raise self.text_error
        return self.body

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False


class FakeSession:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def get(self, url, timeout=None):
        self.calls.append((url, timeout))
        response = self.responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response


def bridge_with(*responses):
    session = FakeSession(responses)
    return QuietBridge(session, "quiet-host", 8765), session


class CoordinatorTests(unittest.IsolatedAsyncioTestCase):
    async def test_status_on_off_and_invalid(self):
        bridge, session = bridge_with(FakeResponse(" ON\n"), FakeResponse("OFF"), FakeResponse("maybe"))
        self.assertTrue((await bridge.async_get_status()).quiet)
        self.assertFalse((await bridge.async_get_status()).quiet)
        with self.assertRaisesRegex(QuietBridgeError, "unexpected status"):
            await bridge.async_get_status()
        self.assertEqual(session.calls[0][0], "http://quiet-host:8765/quiet/status")
        self.assertEqual(session.calls[0][1].total, 10)

    async def test_http_error_timeout_and_client_error(self):
        bridge, _ = bridge_with(FakeResponse("down", status=502))
        with self.assertRaisesRegex(QuietBridgeError, "HTTP 502"):
            await bridge.async_get_status()
        bridge, _ = bridge_with(FakeResponse(text_error=asyncio.TimeoutError()))
        with self.assertRaisesRegex(QuietBridgeError, "timed out"):
            await bridge.async_get_status()
        ClientError = sys.modules["aiohttp"].ClientError
        bridge, _ = bridge_with(ClientError("refused"))
        with self.assertRaisesRegex(QuietBridgeError, "failed"):
            await bridge.async_get_status()

    async def test_metrics_parsing(self):
        bridge, session = bridge_with(FakeResponse('{"ok":true,"cpu_percent":12.5}'), FakeResponse("[]"), FakeResponse("not json"), FakeResponse('{"ok":false,"error":"sensor failure"}'))
        self.assertEqual((await bridge.async_get_metrics())["cpu_percent"], 12.5)
        self.assertEqual(session.calls[0][0], "http://quiet-host:8765/quiet/metrics")
        for remaining in range(3):
            with self.assertRaises(QuietBridgeError):
                await bridge.async_get_metrics()

    async def test_quiet_commands_require_explicit_success(self):
        bridge, session = bridge_with(
            FakeResponse("quiet on done at noon"),
            FakeResponse("QUIET OFF done at noon"),
        )
        await bridge.async_set_quiet(True)
        await bridge.async_set_quiet(False)
        self.assertEqual([c[0].rsplit("/quiet/", 1)[1] for c in session.calls], ["on", "off"])
        for enable, payload in [(True, "QUIET PAUSED"), (True, "QUIET OFF"), (False, "QUIET ON"), (True, "ERROR: not QUIET ON"), (False, "QUIET OFF failed")]:
            bridge, _ = bridge_with(FakeResponse(payload))
            with self.subTest(enable=enable, payload=payload), self.assertRaisesRegex(QuietBridgeError, "rejected"):
                await bridge.async_set_quiet(enable)

    async def test_guard_settings_and_echo_validation(self):
        bridge, session = bridge_with(FakeResponse('{"enabled":true,"idle_resume_seconds":120}'))
        await bridge.async_set_guard()
        self.assertEqual(session.calls[-1][0], "http://quiet-host:8765/quiet/guard")
        bridge, session = bridge_with(FakeResponse('{"enabled":false,"idle_resume_seconds":15}'))
        result = await bridge.async_set_guard(enabled=False, idle_seconds=15)
        self.assertFalse(result["enabled"])
        self.assertTrue(session.calls[-1][0].endswith("/quiet/guard?enabled=false&idle_seconds=15"))
        bridge, session = bridge_with(FakeResponse('{"enabled":true,"idle_resume_seconds":3600}'))
        await bridge.async_set_guard(enabled=True, idle_seconds=3600)
        self.assertTrue(session.calls[-1][0].endswith("?enabled=true&idle_seconds=3600"))
        for bad in (14, 3601):
            bridge, session = bridge_with()
            with self.assertRaisesRegex(QuietBridgeError, "between 15 and 3600"):
                await bridge.async_set_guard(idle_seconds=bad)
            self.assertEqual(session.calls, [])
        for payload, kwargs in [
            ('{"enabled":false,"idle_resume_seconds":120}', {"enabled": True}),
            ('{"enabled":1,"idle_resume_seconds":120}', {"enabled": True}),
            ('{"enabled":true,"idle_resume_seconds":121}', {"idle_seconds": 120}),
            ('not json', {}),
            ('[]', {}),
        ]:
            bridge, _ = bridge_with(FakeResponse(payload))
            with self.subTest(payload=payload, kwargs=kwargs), self.assertRaises(QuietBridgeError):
                await bridge.async_set_guard(**kwargs)

    async def test_pairing_echo_validation_and_encoding(self):
        settings_url = "http://ha.example:8123/config/entities?more-info-entity-id=switch.windows_quiet_quiet_host_quiet_mode&more-info-view=settings"
        echo = json.dumps({"ok": True, "settings_url": settings_url, "source": "home_assistant"})
        bridge, session = bridge_with(FakeResponse(echo))
        result = await bridge.async_set_pairing(settings_url)
        self.assertEqual(result["source"], "home_assistant")
        requested = urlsplit(session.calls[0][0])
        self.assertEqual((requested.scheme, requested.netloc, requested.path), ("http", "quiet-host:8765", "/quiet/pair"))
        self.assertEqual(parse_qs(requested.query)["settings_url"], [settings_url])
        self.assertEqual(session.calls[0][1].total, 10)
        for payload in (
            '{"ok":false,"error":"bad url"}',
            '{"ok":true,"settings_url":"http://evil.example/"}',
            '{"ok":true}',
            'not json',
            '[]',
        ):
            bridge, _ = bridge_with(FakeResponse(payload))
            with self.subTest(payload=payload), self.assertRaises(QuietBridgeError):
                await bridge.async_set_pairing(settings_url)

    async def test_setup_pairs_the_registered_switch_on_ha_url(self):
        setup = types.ModuleType("windows_quiet_setup_probe")
        setup.__package__ = "windows_quiet"
        setup.__file__ = str(PKG / "__init__.py")
        exec(compile((PKG / "__init__.py").read_text(encoding="utf-8"), setup.__file__, "exec"), setup.__dict__)
        entity_id = "switch.windows_quiet_quiet_host_quiet_mode"
        expected = "http://ha.example:8123/config/entities?" + "more-info-entity-id=" + "switch.windows_quiet_quiet_host_quiet_mode" + "&more-info-view=settings"
        echo = json.dumps({"ok": True, "settings_url": expected, "source": "home_assistant"})
        bridge, session = bridge_with(FakeResponse(echo))
        coordinator = types.SimpleNamespace(bridge=bridge)

        def find_entity(platform, domain, unique_id):
            self.assertEqual((platform, domain, unique_id), ("switch", "windows_quiet", "quiet-host:8765_quiet"))
            return entity_id

        registry = types.SimpleNamespace(async_get_entity_id=find_entity)
        with patch.object(sys.modules["homeassistant.helpers.entity_registry"], "async_get", return_value=registry):
            await setup._async_pair_popup(object(), coordinator)
        self.assertEqual(len(session.calls), 1)
        requested = urlsplit(session.calls[0][0])
        self.assertEqual(parse_qs(requested.query)["settings_url"], [expected])
        self.assertTrue(expected.endswith("more-info-view=settings"))

        # A missing entity, old bridge, or network failure is optional: setup continues.
        registry.async_get_entity_id = lambda *args: None
        with patch.object(sys.modules["homeassistant.helpers.entity_registry"], "async_get", return_value=registry):
            await setup._async_pair_popup(object(), coordinator)
        bridge_fail, _ = bridge_with(FakeResponse("HTTP 404", status=404))
        with patch.object(sys.modules["homeassistant.helpers.entity_registry"], "async_get", return_value=types.SimpleNamespace(async_get_entity_id=lambda *a: entity_id)):
            await setup._async_pair_popup(object(), types.SimpleNamespace(bridge=bridge_fail))

    async def test_coordinator_degrades_when_metrics_fail(self):
        metrics = '{"ok":true,"cpu_percent":12.5,"fan_rpm":null}'
        bridge, _ = bridge_with(FakeResponse("ON"), FakeResponse(metrics))
        coord = QuietCoordinator(object(), object(), bridge, 30)
        self.assertEqual(int(coord.update_interval.total_seconds()), 30)
        status = await coord._async_update_data()
        self.assertTrue(status.quiet)
        self.assertEqual(status.metrics["cpu_percent"], 12.5)
        bridge, _ = bridge_with(FakeResponse("ON"), FakeResponse("oops", status=500))
        coord = QuietCoordinator(object(), object(), bridge, 30)
        status = await coord._async_update_data()
        self.assertTrue(status.quiet)
        self.assertIsNone(status.metrics)
        bridge, _ = bridge_with(FakeResponse("unexpected"))
        coord = QuietCoordinator(object(), object(), bridge, 30)
        with self.assertRaises(UpdateFailed):
            await coord._async_update_data()

    async def test_busy_reminder_accepts_only_explicit_in_use_acknowledgement(self):
        payload = {"ok": True, "accepted": True, "reason": "in_use"}
        bridge, session = bridge_with(FakeResponse(json.dumps(payload)))
        self.assertEqual(await bridge.async_notify_busy(), payload)
        self.assertEqual(session.calls[0][0], "http://quiet-host:8765/quiet/remind?reason=in_use")
        self.assertEqual(session.calls[0][1].total, 10)
        for bad in (
            {},
            {"ok": False, "accepted": True, "reason": "in_use"},
            {"ok": True, "accepted": False, "reason": "in_use"},
            {"ok": True, "accepted": 1, "reason": "in_use"},
            {"ok": True, "accepted": True, "reason": "other"},
            {"ok": True, "accepted": True},
        ):
            bridge, session = bridge_with(FakeResponse(json.dumps(bad)))
            with self.subTest(bad=bad), self.assertRaisesRegex(QuietBridgeError, "did not accept in-use reminder"):
                await bridge.async_notify_busy()
        bridge, _ = bridge_with(FakeResponse("down", status=502))
        with self.assertRaisesRegex(QuietBridgeError, "HTTP 502"):
            await bridge.async_notify_busy()

    async def test_quiet_on_reminder_accepts_only_explicit_scheduled_on_acknowledgement(self):
        payload = {"ok": True, "accepted": True, "reason": "scheduled_on"}
        bridge, session = bridge_with(FakeResponse(json.dumps(payload)))
        self.assertEqual(await bridge.async_notify_scheduled_on(), payload)
        self.assertEqual(session.calls[0][0], "http://quiet-host:8765/quiet/remind?reason=scheduled_on")
        self.assertEqual(session.calls[0][1].total, 10)
        for bad in (
            {},
            {"ok": False, "accepted": True, "reason": "scheduled_on"},
            {"ok": True, "accepted": False, "reason": "scheduled_on"},
            {"ok": True, "accepted": 1, "reason": "scheduled_on"},
            {"ok": True, "accepted": True, "reason": "in_use"},
            {"ok": True, "accepted": True},
        ):
            bridge, session = bridge_with(FakeResponse(json.dumps(bad)))
            with self.subTest(bad=bad), self.assertRaisesRegex(QuietBridgeError, "did not accept quiet-on reminder"):
                await bridge.async_notify_scheduled_on()
        bridge, _ = bridge_with(FakeResponse("down", status=502))
        with self.assertRaisesRegex(QuietBridgeError, "HTTP 502"):
            await bridge.async_notify_scheduled_on()


class _RecordingBridge:
    endpoint_key = "quiet-host:8765"

    def __init__(self, fail_on=None, metrics=None, metrics_error=None, notify_error=None, scheduled_notify_error=None):
        self.fail_on = fail_on
        self.notify_error = notify_error
        self.scheduled_notify_error = scheduled_notify_error
        self.metrics = metrics or {
            "activity_guard_alive": True,
            "user_idle_seconds": 120.0,
            "activity_guard_idle_seconds": 120,
        }
        self.metrics_error = metrics_error
        self.quiet_calls = []
        self.metrics_calls = 0
        self.notify_calls = 0
        self.scheduled_notify_calls = 0

    async def async_get_metrics(self):
        self.metrics_calls += 1
        if self.metrics_error is not None:
            raise self.metrics_error
        return self.metrics

    async def async_set_quiet(self, enable):
        self.quiet_calls.append(enable)
        if self.fail_on is enable:
            raise QuietBridgeError("bridge unavailable")

    async def async_notify_busy(self):
        self.notify_calls += 1
        if self.notify_error is not None:
            raise self.notify_error
        return {"ok": True, "accepted": True, "reason": "in_use"}

    async def async_notify_scheduled_on(self):
        self.scheduled_notify_calls += 1
        if self.scheduled_notify_error is not None:
            raise self.scheduled_notify_error
        return {"ok": True, "accepted": True, "reason": "scheduled_on"}


class _RecordingCoordinator:
    def __init__(self, bridge):
        self.bridge = bridge
        self.refreshes = 0
        self.scheduled_on_pending = False
        self.scheduled_on_busy_notified = False
        self.schedule_lock = asyncio.Lock()

    def cancel_scheduled_start(self):
        self.scheduled_on_pending = False
        self.scheduled_on_busy_notified = False

    async def async_request_refresh(self):
        self.refreshes += 1


class ScheduleTests(unittest.IsolatedAsyncioTestCase):
    """Daily boundaries, delayed starts, retry, and failure isolation."""

    IDLE = {
        "activity_guard_alive": True,
        "user_idle_seconds": 150.0,
        "activity_guard_idle_seconds": 120,
        "activity_guard_enabled": True,
        "quiet_requested": False,
        "quiet_applied": False,
    }
    ACTIVE = {**IDLE, "user_idle_seconds": 30.0}

    def _setup_probe(self):
        setup = types.ModuleType("windows_quiet_schedule_probe")
        setup.__package__ = "windows_quiet"
        setup.__file__ = str(PKG / "__init__.py")
        exec(compile((PKG / "__init__.py").read_text(encoding="utf-8"), setup.__file__, "exec"), setup.__dict__)
        return setup

    def _register(self, bridge=None, *, options=None, hass=None):
        bridge = bridge or _RecordingBridge()
        coordinator = _RecordingCoordinator(bridge)
        changes, intervals, unloads = [], [], []
        event_module = sys.modules["homeassistant.helpers.event"]

        def track_change(hass, action, **kwargs):
            callback = (lambda: None)
            changes.append((action, kwargs, callback))
            return callback

        def track_interval(hass, action, interval):
            callback = (lambda: None)
            intervals.append((action, interval, callback))
            return callback

        entry = types.SimpleNamespace(options=options or {"schedule_enabled": True}, async_on_unload=unloads.append)
        with patch.object(event_module, "async_track_time_change", side_effect=track_change), patch.object(event_module, "async_track_time_interval", side_effect=track_interval):
            setup = self._setup_probe()
            setup._async_register_schedule(object() if hass is None else hass, entry, coordinator)
        return bridge, coordinator, changes, intervals, unloads

    async def test_clock_parsing_and_cross_midnight_window(self):
        from datetime import time

        schedule = importlib.import_module("windows_quiet.schedule")
        self.assertEqual(schedule.parse_clock("23:00"), time(23, 0))
        self.assertEqual(schedule.parse_clock("08:05:09"), time(8, 5, 9))
        self.assertEqual(schedule.parse_clock(time(7, 30)), time(7, 30))
        self.assertEqual(schedule.normalize_schedule("23:00", "08:30"), ("23:00:00", "08:30:00"))
        self.assertEqual(schedule.normalize_schedule(time(23, 0, 15), "08:00:00"), ("23:00:15", "08:00:00"))
        for bad in ("24:00", "23:60", "7:00", "23:00:60", "23:00:00:00", "abc", "", None, 2300):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                schedule.parse_clock(bad)
        for start, end in (("23:00", "23:00"), (time(8, 0), "08:00:00"), ("08:00", "8:00")):
            with self.subTest(start=start, end=end), self.assertRaises(ValueError):
                schedule.normalize_schedule(start, end)
        good = {
            "activity_guard_alive": True,
            "user_idle_seconds": 120.0,
            "activity_guard_idle_seconds": 120,
        }
        self.assertTrue(schedule.quiet_start_allowed(good))
        self.assertTrue(schedule.quiet_start_allowed({**good, "user_idle_seconds": 121.5}))
        self.assertFalse(schedule.quiet_start_allowed({**good, "user_idle_seconds": 119.9}))
        self.assertFalse(schedule.quiet_start_allowed({**good, "user_idle_seconds": 0}))
        self.assertFalse(schedule.quiet_start_allowed({**good, "activity_guard_alive": False}))
        self.assertFalse(schedule.quiet_start_allowed({**good, "activity_guard_alive": 1}))
        self.assertFalse(schedule.quiet_start_allowed({"activity_guard_alive": True, "user_idle_seconds": 500}))
        for key, bad in (
            ("user_idle_seconds", None), ("user_idle_seconds", True), ("user_idle_seconds", "500"),
            ("user_idle_seconds", -1), ("user_idle_seconds", float("nan")), ("user_idle_seconds", float("inf")),
            ("activity_guard_idle_seconds", None), ("activity_guard_idle_seconds", False),
            ("activity_guard_idle_seconds", "120"), ("activity_guard_idle_seconds", 0),
            ("activity_guard_idle_seconds", -120), ("activity_guard_idle_seconds", float("nan")),
            ("activity_guard_idle_seconds", float("inf")),
        ):
            with self.subTest(key=key, bad=bad):
                self.assertFalse(schedule.quiet_start_allowed({**good, key: bad}))
        for bad in (None, [], "metrics"):
            self.assertFalse(schedule.quiet_start_allowed(bad))

    async def test_disabled_invalid_and_enabled_registration(self):
        event_module = sys.modules["homeassistant.helpers.event"]
        seen = []

        def reject(*args, **kwargs):
            seen.append((args, kwargs))
            raise AssertionError("disabled or invalid schedule must register nothing")

        with patch.object(event_module, "async_track_time_change", side_effect=reject), patch.object(event_module, "async_track_time_interval", side_effect=reject):
            setup = self._setup_probe()
            for options in ({}, {"schedule_enabled": False, "schedule_start": "23:00", "schedule_end": "08:00"}, {"schedule_enabled": True, "schedule_start": "08:00", "schedule_end": "08:00"}):
                unloads = []
                entry = types.SimpleNamespace(options=options, async_on_unload=unloads.append)
                setup._async_register_schedule(object(), entry, _RecordingCoordinator(_RecordingBridge()))
                self.assertEqual(unloads, [])
        self.assertEqual(seen, [])

        bridge, coordinator, changes, intervals, unloads = self._register(options={"schedule_enabled": True, "schedule_start": "23:00", "schedule_end": "08:30:15"})
        self.assertEqual([item[1] for item in changes], [
            {"hour": 23, "minute": 0, "second": 0},
            {"hour": 8, "minute": 30, "second": 15},
        ])
        self.assertEqual(len(intervals), 1)
        self.assertEqual(intervals[0][1].total_seconds(), 15)
        self.assertEqual(unloads, [item[2] for item in changes] + [intervals[0][2]])

        marker = object()
        await changes[0][0](marker)
        await changes[1][0](marker)
        self.assertEqual(bridge.quiet_calls, [True, False])
        self.assertEqual(bridge.metrics_calls, 1)
        self.assertEqual(coordinator.refreshes, 2)
        self.assertFalse(coordinator.scheduled_on_pending)

    async def test_idle_start_applies_and_only_successful_reminder_enabled_shows_toast(self):
        for enabled in (True, False, None):
            metrics = {**self.IDLE, "activity_guard_enabled": enabled}
            with self.subTest(enabled=enabled):
                bridge, coordinator, changes, intervals, _ = self._register(_RecordingBridge(metrics=metrics))
                await changes[0][0](None)
                self.assertEqual(bridge.quiet_calls, [True])
                self.assertEqual(bridge.metrics_calls, 1)
                self.assertEqual(bridge.scheduled_notify_calls, int(enabled is True))
                self.assertEqual(bridge.notify_calls, 0)
                self.assertEqual(coordinator.refreshes, 1)
                self.assertFalse(coordinator.scheduled_on_pending)
                await intervals[0][0](None)
                self.assertEqual(bridge.metrics_calls, 1)
                self.assertEqual(bridge.quiet_calls, [True])

        for flag in ("quiet_requested", "quiet_applied"):
            with self.subTest(flag=flag):
                bridge, coordinator, changes, intervals, _ = self._register(_RecordingBridge(metrics={**self.IDLE, flag: True}))
                await changes[0][0](None)
                self.assertEqual(bridge.quiet_calls, [])
                self.assertEqual(bridge.notify_calls, 0)
                self.assertEqual(bridge.scheduled_notify_calls, 0)
                self.assertFalse(coordinator.scheduled_on_pending)
                await intervals[0][0](None)
                self.assertEqual(bridge.metrics_calls, 1)

    async def test_active_start_delays_and_retries_until_idle_then_notifies(self):
        bridge, coordinator, changes, intervals, _ = self._register(_RecordingBridge(metrics=dict(self.ACTIVE)))
        await changes[0][0](None)
        self.assertEqual(bridge.metrics_calls, 1)
        self.assertEqual(bridge.quiet_calls, [])
        self.assertEqual(bridge.notify_calls, 1)
        self.assertEqual(bridge.scheduled_notify_calls, 0)
        self.assertEqual(coordinator.refreshes, 0)
        self.assertTrue(coordinator.scheduled_on_pending)
        retry = intervals[0][0]
        # Still in use: retry reads facts again, but does not repeat the busy toast.
        await retry(None)
        self.assertEqual(bridge.metrics_calls, 2)
        self.assertEqual(bridge.quiet_calls, [])
        self.assertEqual(bridge.notify_calls, 1)
        self.assertEqual(bridge.scheduled_notify_calls, 0)
        self.assertTrue(coordinator.scheduled_on_pending)
        # The same delayed start now completes once the threshold is reached.
        bridge.metrics = dict(self.IDLE)
        await retry(None)
        self.assertEqual(bridge.metrics_calls, 3)
        self.assertEqual(bridge.quiet_calls, [True])
        self.assertEqual(bridge.notify_calls, 1)
        self.assertEqual(bridge.scheduled_notify_calls, 1)
        self.assertEqual(coordinator.refreshes, 1)
        self.assertFalse(coordinator.scheduled_on_pending)
        await retry(None)
        self.assertEqual(bridge.metrics_calls, 3)
        self.assertEqual(bridge.quiet_calls, [True])
        self.assertEqual(bridge.scheduled_notify_calls, 1)

    async def test_active_start_with_reminders_disabled_still_delays_until_idle(self):
        for enabled in (False, None):
            with self.subTest(enabled=enabled):
                bridge, coordinator, changes, intervals, _ = self._register(_RecordingBridge(metrics={**self.ACTIVE, "activity_guard_enabled": enabled}))
                await changes[0][0](None)
                self.assertEqual(bridge.quiet_calls, [])
                self.assertEqual(bridge.notify_calls, 0)
                self.assertTrue(coordinator.scheduled_on_pending)
                bridge.metrics = {**self.IDLE, "activity_guard_enabled": enabled}
                await intervals[0][0](None)
                self.assertEqual(bridge.quiet_calls, [True])
                self.assertEqual(bridge.scheduled_notify_calls, 0)
                self.assertEqual(coordinator.refreshes, 1)
                self.assertFalse(coordinator.scheduled_on_pending)

    async def test_unverifiable_activity_and_metrics_errors_delay_instead_of_cancelling(self):
        cases = (
            ({"activity_guard_alive": False, "user_idle_seconds": 0.0, "activity_guard_idle_seconds": 120}, None),
            ({"activity_guard_alive": True, "user_idle_seconds": None, "activity_guard_idle_seconds": 120}, None),
            ({"activity_guard_alive": True, "user_idle_seconds": 500, "activity_guard_idle_seconds": 120}, QuietBridgeError("metrics down")),
        )
        for metrics, metrics_error in cases:
            with self.subTest(metrics=metrics, error=metrics_error):
                bridge, coordinator, changes, intervals, _ = self._register(_RecordingBridge(metrics=dict(metrics), metrics_error=metrics_error))
                await changes[0][0](None)
                self.assertEqual(bridge.metrics_calls, 1)
                self.assertEqual(bridge.quiet_calls, [])
                self.assertEqual(bridge.notify_calls, 0)
                self.assertEqual(bridge.scheduled_notify_calls, 0)
                self.assertTrue(coordinator.scheduled_on_pending)
                bridge.metrics = dict(self.IDLE)
                bridge.metrics_error = None
                await intervals[0][0](None)
                self.assertEqual(bridge.quiet_calls, [True])
                self.assertEqual(bridge.scheduled_notify_calls, 1)
                self.assertEqual(coordinator.refreshes, 1)
                self.assertFalse(coordinator.scheduled_on_pending)

    async def test_busy_toast_failure_is_optional_and_never_repeats(self):
        bridge, coordinator, changes, intervals, _ = self._register(_RecordingBridge(metrics=dict(self.ACTIVE), notify_error=QuietBridgeError("popup down")))
        await changes[0][0](None)
        self.assertEqual(bridge.notify_calls, 1)
        self.assertTrue(coordinator.scheduled_on_pending)
        await intervals[0][0](None)
        self.assertEqual(bridge.notify_calls, 1)
        bridge.metrics = dict(self.IDLE)
        await intervals[0][0](None)
        self.assertEqual(bridge.quiet_calls, [True])
        self.assertEqual(bridge.scheduled_notify_calls, 1)
        self.assertFalse(coordinator.scheduled_on_pending)

    async def test_quiet_on_toast_failure_keeps_applied_quiet_and_clears_pending(self):
        bridge, coordinator, changes, intervals, _ = self._register(_RecordingBridge(metrics=dict(self.IDLE), scheduled_notify_error=QuietBridgeError("popup down")))
        await changes[0][0](None)
        self.assertEqual(bridge.quiet_calls, [True])
        self.assertEqual(bridge.scheduled_notify_calls, 1)
        self.assertEqual(coordinator.refreshes, 1)
        self.assertFalse(coordinator.scheduled_on_pending)
        await intervals[0][0](None)
        self.assertEqual(bridge.metrics_calls, 1)

    async def test_start_failure_retries_same_delayed_start_until_success(self):
        bridge, coordinator, changes, intervals, _ = self._register(_RecordingBridge(metrics=dict(self.IDLE), fail_on=True))
        await changes[0][0](None)
        self.assertEqual(bridge.quiet_calls, [True])
        self.assertTrue(coordinator.scheduled_on_pending)
        self.assertEqual(bridge.scheduled_notify_calls, 0)
        self.assertEqual(coordinator.refreshes, 0)
        await intervals[0][0](None)
        self.assertEqual(bridge.quiet_calls, [True, True])
        self.assertTrue(coordinator.scheduled_on_pending)
        bridge.fail_on = None
        await intervals[0][0](None)
        self.assertEqual(bridge.quiet_calls, [True, True, True])
        self.assertEqual(bridge.scheduled_notify_calls, 1)
        self.assertEqual(coordinator.refreshes, 1)
        self.assertFalse(coordinator.scheduled_on_pending)

    async def test_end_boundary_clears_pending_and_off_is_ungated_even_on_failure(self):
        bridge, coordinator, changes, intervals, _ = self._register(_RecordingBridge(metrics=dict(self.ACTIVE)))
        await changes[0][0](None)
        self.assertTrue(coordinator.scheduled_on_pending)
        await changes[1][0](None)
        self.assertEqual(bridge.quiet_calls, [False])
        self.assertFalse(coordinator.scheduled_on_pending)
        self.assertFalse(coordinator.scheduled_on_busy_notified)
        self.assertEqual(coordinator.refreshes, 1)
        await intervals[0][0](None)
        self.assertEqual(bridge.metrics_calls, 1)
        self.assertEqual(bridge.quiet_calls, [False])

        bridge, coordinator, changes, intervals, _ = self._register(_RecordingBridge(metrics=dict(self.ACTIVE), fail_on=False))
        await changes[0][0](None)
        self.assertTrue(coordinator.scheduled_on_pending)
        await changes[1][0](None)
        self.assertEqual(bridge.quiet_calls, [False])
        self.assertFalse(coordinator.scheduled_on_pending)
        self.assertEqual(coordinator.refreshes, 0)
        await intervals[0][0](None)
        self.assertEqual(bridge.metrics_calls, 1)
        self.assertEqual(bridge.quiet_calls, [False])

    def test_activity_classification_is_tri_state(self):
        schedule = importlib.import_module("windows_quiet.schedule")
        base = {"activity_guard_alive": True, "user_idle_seconds": 30.0, "activity_guard_idle_seconds": 120}
        self.assertEqual(schedule.quiet_start_status(base), "active")
        self.assertEqual(schedule.quiet_start_status({**base, "user_idle_seconds": 120}), "idle")
        for bad in ({**base, "activity_guard_alive": False}, {**base, "user_idle_seconds": None}, {**base, "activity_guard_idle_seconds": 0}, None):
            self.assertEqual(schedule.quiet_start_status(bad), "unavailable")

METRICS = {
    "ok": True,
    "cpu_percent": 12.5,
    "cpu_cap_percent": 100,
    "memory_percent": 55.5,
    "memory_total_mb": 32536,
    "memory_used_mb": 18057,
    "volume_percent": 43,
    "audio_muted": False,
    "fan_rpm": None,
    "fan_available": False,
    "user_idle_seconds": 3.5,
    "quiet_requested": True,
    "quiet_applied": True,
    "activity_guard_enabled": True,
    "activity_guard_idle_seconds": 120,
    "activity_guard_alive": True,
    "activity_suspended": False,
    "suspended_reason": "",
    "activity_guard_active": True,
}


class FakeBridge:
    endpoint_key = "quiet-host:8765"
    host = "quiet-host"
    base_url = "http://quiet-host:8765"

    def __init__(self, error=None):
        self.error = error
        self.quiet_calls = []
        self.guard_calls = []

    async def async_set_quiet(self, enable):
        self.quiet_calls.append(enable)
        if self.error:
            raise self.error

    async def async_set_guard(self, **kwargs):
        self.guard_calls.append(kwargs)
        if self.error:
            raise self.error
        return {"enabled": True, "idle_resume_seconds": 120}


class FakeCoordinator:
    def __init__(self, data, bridge=None):
        self.data = data
        self.bridge = bridge or FakeBridge()
        self.refreshes = 0
        self.scheduled_on_pending = False
        self.scheduled_on_busy_notified = False
        self.schedule_lock = asyncio.Lock()

    def cancel_scheduled_start(self):
        self.scheduled_on_pending = False
        self.scheduled_on_busy_notified = False

    async def async_request_refresh(self):
        self.refreshes += 1


def live_coordinator(**overrides):
    metrics = dict(METRICS)
    metrics.update(overrides)
    return FakeCoordinator(QuietStatus(True, "QUIET ON", metrics))


class SensorTests(unittest.TestCase):
    def sensor_named(self, key, coord=None):
        description = next(d for d in sensor.SENSORS if d.key == key)
        return sensor.QuietSensor(coord or live_coordinator(), description), description

    def test_descriptions_units_and_values(self):
        expected = {"cpu_usage": ("cpu_percent", "%"), "memory_usage": ("memory_percent", "%"), "volume": ("volume_percent", "%"), "fan_speed": ("fan_rpm", "RPM")}
        for key, (metric, unit) in expected.items():
            ent, description = self.sensor_named(key)
            self.assertEqual(description.metric_key, metric)
            self.assertEqual(description.native_unit_of_measurement, unit)
            self.assertEqual(description.state_class, "measurement")
            self.assertEqual(ent.native_value, float(METRICS[metric]) if METRICS[metric] is not None else None)
        ent, _ = self.sensor_named("memory_usage")
        self.assertEqual(ent.extra_state_attributes, {"memory_total_mb": 32536.0, "memory_used_mb": 18057.0})
        self.assertEqual(ent._attr_unique_id, "quiet-host:8765_memory_usage")
        ent, _ = self.sensor_named("volume")
        self.assertEqual(ent.extra_state_attributes, {"muted": False})
        ent.entity_description = types.SimpleNamespace(key="x", metric_key="fan_rpm")
        coord = live_coordinator(fan_rpm=1200, fan_available=True)
        coord.data = QuietStatus(True, "QUIET ON", {"fan_rpm": 1200})
        ent.coordinator = coord
        self.assertTrue(ent.available)
        self.assertEqual(ent.native_value, 1200.0)
        self.assertEqual(ent.extra_state_attributes, {"available": True})

    def test_fan_unavailable_when_metric_missing(self):
        ent, _ = self.sensor_named("fan_speed")
        self.assertFalse(ent.available)
        self.assertIsNone(ent.native_value)
        self.assertEqual(ent.extra_state_attributes, {"available": False})
        for bad in (True, "12", None, [], {}):
            coord = FakeCoordinator(QuietStatus(True, "ON", {"volume_percent": bad}))
            ent, _ = self.sensor_named("volume", coord)
            self.assertIsNone(ent.native_value)

    def test_no_data_is_unavailable(self):
        ent, _ = self.sensor_named("cpu_usage", FakeCoordinator(None))
        self.assertFalse(ent.available)
        self.assertIsNone(ent.native_value)
        self.assertEqual(ent.extra_state_attributes, {})


class SwitchTests(unittest.IsolatedAsyncioTestCase):
    async def test_quiet_switch_state_attributes_and_commands(self):
        coord = live_coordinator()
        ent = switch.QuietSwitch(coord)
        self.assertTrue(ent.is_on)
        attrs = ent.extra_state_attributes
        self.assertEqual(attrs["status_text"], "QUIET ON")
        for key, value in METRICS.items():
            if key != "ok" and value is not None:
                self.assertEqual(attrs[key], value)
        self.assertEqual(ent._attr_unique_id, "quiet-host:8765_quiet")
        await ent.async_turn_on()
        await ent.async_turn_off()
        self.assertEqual(coord.bridge.quiet_calls, [True, False])
        self.assertEqual(coord.refreshes, 2)
        coord.data = QuietStatus(False, "OFF")
        self.assertFalse(ent.is_on)
        self.assertEqual(ent.extra_state_attributes, {"status_text": "OFF", "scheduled_on_pending": False})

    async def test_quiet_switch_wraps_errors_without_refresh(self):
        error = QuietBridgeError("rejected")
        coord = live_coordinator()
        coord.bridge = FakeBridge(error)
        ent = switch.QuietSwitch(coord)
        with self.assertRaisesRegex(HomeAssistantError, "bridge: rejected"):
            await ent.async_turn_on()
        self.assertEqual(coord.refreshes, 0)

    async def test_manual_switch_clears_delayed_start_and_pending_attribute(self):
        coord = live_coordinator()
        ent = switch.QuietSwitch(coord)
        for enable, pending in ((True, False), (False, True)):
            coord.scheduled_on_pending = pending
            coord.scheduled_on_busy_notified = True
            if enable:
                await ent.async_turn_on()
            else:
                await ent.async_turn_off()
            self.assertFalse(coord.scheduled_on_pending)
            self.assertFalse(coord.scheduled_on_busy_notified)
            self.assertEqual(ent.extra_state_attributes["scheduled_on_pending"], False)
        self.assertEqual(coord.bridge.quiet_calls, [True, False])
        # A failed manual command does not silently cancel the pending schedule.
        coord.scheduled_on_pending = True
        coord.bridge = FakeBridge(QuietBridgeError("rejected"))
        with self.assertRaises(HomeAssistantError):
            await ent.async_turn_off()
        self.assertTrue(coord.scheduled_on_pending)

    async def test_guard_switch_exposes_settings_without_suspending_quiet(self):
        coord = live_coordinator()
        ent = switch.QuietGuardSwitch(coord)
        self.assertTrue(ent.available)
        self.assertTrue(ent.is_on)
        attrs = ent.extra_state_attributes
        self.assertTrue(attrs["quiet_applied"])
        self.assertTrue(attrs["activity_guard_alive"])
        self.assertNotIn("cpu_percent", attrs)
        await ent.async_turn_off()
        await ent.async_turn_on()
        self.assertEqual(coord.bridge.guard_calls, [{"enabled": False}, {"enabled": True}])
        self.assertEqual(coord.bridge.quiet_calls, [])
        self.assertEqual(coord.refreshes, 2)
        coord.data = QuietStatus(True, "QUIET ON", {"quiet_requested": True})
        self.assertFalse(ent.available)
        self.assertFalse(ent.is_on)
        coord.bridge = FakeBridge(QuietBridgeError("guard down"))
        with self.assertRaisesRegex(HomeAssistantError, "return reminder: guard down"):
            await ent.async_turn_on()
        self.assertEqual(coord.refreshes, 2)


class NumberTests(unittest.IsolatedAsyncioTestCase):
    async def test_idle_threshold_entity(self):
        coord = live_coordinator()
        ent = number.QuietIdleNumber(coord)
        self.assertTrue(ent.available)
        self.assertEqual(ent.native_value, 120.0)
        self.assertEqual(ent._attr_unique_id, "quiet-host:8765_guard_idle_seconds")
        self.assertEqual((ent._attr_native_min_value, ent._attr_native_max_value, ent._attr_native_step), (15, 3600, 1))
        self.assertEqual(ent.extra_state_attributes, {"activity_guard_alive": True, "activity_guard_active": True, "user_idle_seconds": 3.5})
        await ent.async_set_native_value(120.4)
        await ent.async_set_native_value(120.6)
        self.assertEqual(coord.bridge.guard_calls, [{"idle_seconds": 120}, {"idle_seconds": 121}])
        self.assertEqual(coord.bridge.quiet_calls, [])
        self.assertEqual(coord.refreshes, 2)
        for bad in (14.4, 3600.6, float("inf")):
            with self.assertRaises((HomeAssistantError, OverflowError, ValueError)):
                await ent.async_set_native_value(bad)
        coord.bridge = FakeBridge(QuietBridgeError("invalid value"))
        with self.assertRaisesRegex(HomeAssistantError, "return reminder: invalid value"):
            await ent.async_set_native_value(120)
        for bad in (True, "120", None):
            coord.data = QuietStatus(True, "ON", {"activity_guard_idle_seconds": bad})
            self.assertIsNone(ent.native_value)
        coord.data = QuietStatus(True, "ON", {})
        self.assertFalse(ent.available)

    async def test_invalid_objects_do_not_call_bridge(self):
        coord = live_coordinator()
        ent = number.QuietIdleNumber(coord)
        for bad in ("120", None, True, float("nan")):
            with self.assertRaises((HomeAssistantError, TypeError, ValueError)):
                await ent.async_set_native_value(bad)
        self.assertEqual(coord.bridge.guard_calls, [])
        self.assertEqual(coord.refreshes, 0)


class ProxyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        path = REPO / "bridge" / "lan-proxy.py"
        loader = SourceFileLoader("quiet_lan_proxy_under_test", str(path))
        spec = importlib.util.spec_from_loader(loader.name, loader)
        cls.proxy = importlib.util.module_from_spec(spec)
        loader.exec_module(cls.proxy)

    def setUp(self):
        self.proxy._LAST_STATUS.update(text=None, at=0.0)

    def test_default_is_fail_closed_and_loopback_is_allowed(self):
        p = self.proxy
        self.assertEqual(p.ALLOW, ())
        for address in ("127.0.0.1", "127.0.0.2", "::1", "::ffff:127.0.0.1"):
            self.assertTrue(p.allowed(address), address)
        for address in ("192.168.1.50", "not-an-ip", ""):
            self.assertFalse(p.allowed(address), address)
        with patch.object(p, "ALLOW", ("192.168.1.50",)):
            self.assertTrue(p.allowed("192.168.1.50"))
            self.assertFalse(p.allowed("192.168.1.51"))

    def test_request_logging_tolerates_pythonw_without_stderr(self):
        p = self.proxy
        handler = object.__new__(p.Handler)
        handler.client_address = ("127.0.0.1", 12345)
        with patch.object(p.sys, "stderr", None):
            p.Handler.log_message(handler, '"GET /quiet/status HTTP/1.1" %s', 200)

    def make_handler(self, path, address="127.0.0.1"):
        p = self.proxy
        class Capture(p.Handler):
            def __init__(self, request_path, client):
                self.path = request_path
                self.client_address = (client, 12345)
                self.request_version = "HTTP/1.1"
                self.requestline = "GET " + request_path + " HTTP/1.1"
                self.command = "GET"
                self.headers = {}
                self.wfile = io.BytesIO()
                self.captured = []
            def log_message(self, *args):
                pass
            def _reply(self, code, body, ctype="text/plain; charset=utf-8"):
                self.captured.append((code, body, ctype))
        return Capture(path, address)

    def test_forbidden_and_not_found_paths_never_reach_upstream(self):
        with patch.object(self.proxy.http.client, "HTTPConnection") as upstream:
            h = self.make_handler("/quiet/status", "192.168.1.50")
            h.do_GET()
            self.assertEqual(h.captured[0][0], 403)
            self.assertIn("not allowed", h.captured[0][1])
            for path in ("/", "/quiet", "/quietx/on", "/admin"):
                h = self.make_handler(path)
                h.do_GET()
                self.assertEqual(h.captured[-1][0], 404)
            upstream.assert_not_called()

    def test_read_only_get_is_forwarded_without_redirect(self):
        p = self.proxy
        class Upstream:
            status = 200
            def __init__(self, host, port, timeout):
                self.args = (host, port, timeout)
                self.requested = None
            def request(self, method, path):
                self.requested = (method, path)
            def getresponse(self):
                return self
            def read(self):
                return b"QUIET ON done"
            def getheader(self, name):
                return "text/plain"
            def close(self):
                pass
        instances = []
        def factory(*args, **kwargs):
            obj = Upstream(*args, **kwargs)
            instances.append(obj)
            return obj
        with patch.object(p.http.client, "HTTPConnection", side_effect=factory):
            h = self.make_handler("/quiet/on?x=1")
            h.do_GET()
            self.assertEqual(h.captured, [])
            self.assertNotIn("do_POST", p.Handler.__dict__)
        self.assertEqual(instances[-1].requested, ("GET", "/quiet/on?x=1"))
        self.assertEqual(instances[-1].args, ("127.0.0.1", 8766, 90))
        self.assertIn(b"QUIET ON done", h.wfile.getvalue())

    def test_status_cache_only_after_success_and_only_for_300s(self):
        p = self.proxy
        now = 1000.0
        with patch.object(p.http.client, "HTTPConnection", side_effect=OSError("busy")), patch.object(p.time, "time", return_value=now):
            h = self.make_handler("/quiet/status")
            h.do_GET()
            self.assertEqual(h.captured[-1][0], 502)
            p._LAST_STATUS.update(text="QUIET ON done", at=now - 300.1)
            h = self.make_handler("/quiet/status")
            h.do_GET()
            self.assertEqual(h.captured[-1][0], 502)
            p._LAST_STATUS.update(text="QUIET ON done", at=now - 300.0)
            h = self.make_handler("/quiet/status")
            h.do_GET()
            self.assertEqual(h.captured, [])
            raw = h.wfile.getvalue()
            self.assertIn(b"X-Stale: 1", raw)
            self.assertTrue(raw.endswith(b"QUIET ON done"))
            self.assertNotIn("X-Stale", p._LAST_STATUS)


class RepositoryContracts(unittest.TestCase):
    def test_manifest_hacs_and_translations(self):
        manifest = json.loads((PKG / "manifest.json").read_text(encoding="utf-8"))
        hacs = json.loads((REPO / "hacs.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["domain"], "windows_quiet")
        self.assertEqual(manifest["version"], "0.9.0")
        self.assertEqual(manifest["iot_class"], "local_polling")
        self.assertEqual(hacs["name"], "Windows Quiet Mode")
        en = json.loads((PKG / "translations" / "en.json").read_text(encoding="utf-8"))
        zh = json.loads((PKG / "translations" / "zh-Hans.json").read_text(encoding="utf-8"))
        self.assertEqual((PKG / "strings.json").read_text(encoding="utf-8"), (PKG / "translations" / "en.json").read_text(encoding="utf-8"))
        self.assertIn("config", en)
        self.assertIn("config", zh)
        for platform in ("switch", "number", "sensor"):
            self.assertIn(platform, en["entity"])
        self.assertEqual(en["entity"]["number"]["guard_idle_seconds"]["name"], "Away threshold")
        self.assertTrue(zh["entity"]["number"]["guard_idle_seconds"]["name"])

    def test_installer_required_list_matches_actual_bridge_files(self):
        text = (REPO / "bridge" / "install.ps1").read_text(encoding="ascii")
        match = re.search(r"\$required = @\(([^)]+)\)", text)
        self.assertIsNotNone(match)
        required = re.findall(r"'([^']+)'", match.group(1))
        for name in ("quiet-return-popup.ps1", "quiet-busy-popup.ps1", "quiet-popup-guard.ps1"):
            self.assertIn(name, required)
        self.assertNotIn("quiet-return-toast.ps1", required)
        self.assertNotIn("-WindowStyle Hidden -Wait", text)
        self.assertNotIn("schtasks.exe /Query", text)
        self.assertIn("Get-ScheduledTask -TaskName $t -ErrorAction SilentlyContinue", text)
        for name in required:
            self.assertTrue((REPO / "bridge" / name).is_file(), name)
        for name in ("quiet-return-popup.ps1", "quiet-watchdog.vbs", "ha-bridge.vbs"):
            self.assertTrue((REPO / "bridge" / name).is_file(), name)

    def test_public_candidates_contain_no_private_lan_address(self):
        listing = subprocess.run(["git", "-C", str(REPO), "ls-files", "--cached", "--others", "--exclude-standard", "-z"], check=True, capture_output=True)
        files = [name for name in listing.stdout.decode("utf-8").split("\0") if name]
        self.assertTrue(files)
        private_address = re.compile(r"192\.168\.3\.\d+")
        for name in files:
            path = REPO / name
            if not path.is_file() or "__pycache__" in path.parts:
                continue
            text = path.read_text(encoding="utf-8", errors="ignore")
            self.assertIsNone(private_address.search(text), name)
            self.assertNotIn("D:" + "/AI/", text, name)
            self.assertNotIn("quiet-" + "guard.log", text, name)

    def test_config_flow_does_not_prefill_a_site_address(self):
        text = (PKG / "config_flow.py").read_text(encoding="utf-8")
        self.assertIn("vol.Required(CONF_HOST): str", text)
        self.assertNotRegex(text, r'vol\.Required\(CONF_HOST,[^)]*default=')

    def test_card_version_matches_backend_registration(self):
        backend = (PKG / "frontend.py").read_text(encoding="utf-8")
        js = (PKG / "frontend" / "quiet-card.js").read_text(encoding="utf-8")
        version = re.search(r"CARD_VERSION\s*=\s*['\"]([^'\"]+)", backend).group(1)
        self.assertIn(version, js.splitlines()[0] if js.startswith("//") else js)
        self.assertIn("windows-quiet-card", js)


class OnboardingContracts(unittest.TestCase):
    """Release, installer, and automatic-pairing documentation contracts."""

    def test_validation_workflows_follow_hacs_prerequisites(self):
        manifest = json.loads((PKG / "manifest.json").read_text(encoding="utf-8"))
        self.assertIn("http", manifest["dependencies"])
        self.assertIn("frontend", manifest["dependencies"])
        validate = (REPO / ".github" / "workflows" / "validate.yml").read_text(encoding="utf-8")
        hassfest = (REPO / ".github" / "workflows" / "hassfest.yml").read_text(encoding="utf-8")
        self.assertIn("hacs/action@main", validate)
        self.assertIn("category: integration", validate)
        self.assertNotIn("ignore:", validate)
        self.assertIn("home-assistant/actions/hassfest@master", hassfest)
        for workflow in (validate, hassfest):
            self.assertIn("permissions: {}", workflow)
            self.assertIn("workflow_dispatch", workflow)
            self.assertIn("cron:", workflow)
        self.assertTrue((PKG / "brand" / "icon.png").is_file())

    def test_windows_installer_version_and_payload_match_repo(self):
        manifest = json.loads((PKG / "manifest.json").read_text(encoding="utf-8"))
        installer = (REPO / "windows" / "Install-WindowsQuiet.ps1").read_text(encoding="ascii")
        launcher = (REPO / "windows" / "Install-WindowsQuiet.cmd").read_text(encoding="ascii")
        self.assertRegex(installer, r"\$version\s*=\s*'" + re.escape(manifest["version"]) + "'")
        self.assertIn('%~dp0Install-WindowsQuiet.ps1', launcher)
        self.assertIn('-ExecutionPolicy Bypass', launcher)
        match = re.search(r"\$runtimeFiles\s*=\s*@\((.*?)\)", installer, re.S)
        self.assertIsNotNone(match)
        names = re.findall(r"'([^']+)'", match.group(1))
        expected = {"audio-control.ps1", "ha-bridge.ps1", "ha-bridge.vbs", "lan-proxy.py", "metrics.ps1", "quiet-activity-guard.ps1", "quiet-activity-guard.vbs", "quiet-return-popup.ps1", "quiet-busy-popup.ps1", "quiet-popup-guard.ps1", "quiet-watchdog.ps1", "quiet-watchdog.vbs", "install.ps1"}
        self.assertEqual(set(names), expected)
        self.assertEqual(len(names), len(expected))
        for name in names:
            self.assertTrue((REPO / "bridge" / name).is_file(), name)
        # Existing scheduled-task installs must upgrade in place, including the Store Python runtime name.
        self.assertIn("function Find-InstalledBridgeDir", installer)
        self.assertIn("Get-ScheduledTask -TaskName 'WindowsQuietWatchdog'", installer)
        self.assertIn("upgrading in place", installer)
        self.assertIn("python[0-9.]+", installer)
        self.assertIn("Find-Python -ExistingDir $target", installer)
        for behavior in ("Python.Python.3.12", "--scope user", "WindowsQuietWatchdog", "quiet-bridge-version.txt", "InstallDir", "Win32_Process"):
            self.assertIn(behavior, installer, behavior)

    def test_windows_bundle_is_reproducible_and_exact(self):
        spec = importlib.util.spec_from_file_location("wq_bundle_probe", str(REPO / "windows" / "build_bundle.py"))
        builder = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(builder)
        with tempfile.TemporaryDirectory() as tmp:
            first, sums = builder.build(Path(tmp))
            digest = hashlib.sha256(first.read_bytes()).hexdigest()
            second, _ = builder.build(Path(tmp))
            self.assertEqual(digest, hashlib.sha256(second.read_bytes()).hexdigest())
            self.assertEqual(sums.read_text(encoding="ascii").strip(), digest + "  " + first.name)
            with zipfile.ZipFile(first) as archive:
                self.assertIsNone(archive.testzip())
                names = archive.namelist()
                self.assertEqual(len(names), 16)
                self.assertIn("Install-WindowsQuiet.cmd", names)
                self.assertIn("Install-WindowsQuiet.ps1", names)
                self.assertIn("README.txt", names)
                for name in names:
                    if name.startswith("bridge/"):
                        source = (REPO / "bridge" / name.split("/", 1)[1]).read_bytes()
                    else:
                        source = (REPO / "windows" / name).read_bytes()
                    self.assertEqual(archive.read(name), source, name)
                self.assertFalse(any(".bak-" in name or "toast" in name for name in names))

    def test_pairing_is_documented_and_popup_prefers_ha_settings(self):
        readme = (REPO / "README.md").read_text(encoding="utf-8")
        self.assertIn("/quiet/pair", readme)
        self.assertIn("quiet-pair.json", readme)
        popup = (REPO / "bridge" / "quiet-return-popup.ps1").read_text(encoding="utf-8-sig")
        self.assertIn("quiet-popup.json", popup)
        self.assertIn("quiet-pair.json", popup)
        self.assertLess(popup.index("'quiet-popup.json'"), popup.index("'quiet-pair.json'"))
        bridge = (REPO / "bridge" / "ha-bridge.ps1").read_text(encoding="utf-8-sig")
        self.assertIn("function Invoke-PairPopup", bridge)
        self.assertIn("'/quiet/pair'", bridge)
        self.assertIn("source = 'home_assistant'", bridge)
        self.assertIn("http", bridge)

    def test_reminders_guard_fullscreen_and_busy_popup_offers_manual_quiet(self):
        guard = (REPO / "bridge" / "quiet-popup-guard.ps1").read_text(encoding="ascii")
        for token in ("DwmGetWindowAttribute", "SHQueryUserNotificationState", "MonitorFromWindow", "fullscreen-rect:", "fullscreen-quns:", "function Test-QuietWindowSuppressed"):
            self.assertIn(token, guard)
        self.assertIn("Suppress = $true", guard)
        for name in ("quiet-return-popup.ps1", "quiet-busy-popup.ps1"):
            popup = (REPO / "bridge" / name).read_text(encoding="utf-8-sig")
            for token in ("quiet-popup-guard.ps1", "Initialize-QuietWindowGuard", "Test-QuietWindowSuppressed", "popup-hidden-midshow", "Interval = 250"):
                self.assertIn(token, popup, name)
            self.assertNotIn("SetForegroundWindow", popup, name)
            self.assertNotIn("SendKeys", popup, name)
        busy = (REPO / "bridge" / "quiet-busy-popup.ps1").read_text(encoding="utf-8-sig")
        for token in ("Local\\WindowsQuietReturnPopup", "ShowWithoutActivation", "0x00000080 | 0x08000000", "ValidateSet('in_use', 'scheduled_on')", "正在使用，已延迟静音", "稍后自动静音", "立即静音", "/quiet/on", "QUIET ON", "action=quiet-on", "夜间静音已开启", "知道了", "Test-QuietApplied", "quiet-mode.json", "WaitOne(1500)", "AddSeconds(10)", "popup-auto-closed mode=in_use reason=quiet-applied", "reason=timeout"):
            self.assertIn(token, busy)
        self.assertNotIn("本次不会自动静音", busy)
        bridge = (REPO / "bridge" / "ha-bridge.ps1").read_text(encoding="utf-8-sig")
        for token in ("function Invoke-QuietReminder", "'/quiet/remind'", "quiet-busy-popup.ps1", "accepted = $true", "reason = $mode", "' -Mode ' + $mode", "scheduled_on"):
            self.assertIn(token, bridge)
        readme = (REPO / "README.md").read_text(encoding="utf-8")
        for token in ("夜间静音已开启", "约每 15 秒", "稍后自动静音", "全屏游戏"):
            self.assertIn(token, readme)
        self.assertNotIn("不会稍后自动补开", readme)

    def test_return_popup_closes_when_quiet_is_no_longer_applied(self):
        popup = (REPO / "bridge" / "quiet-return-popup.ps1").read_text(encoding="utf-8-sig")
        for token in ("function Test-QuietReminderActive", "'quiet-mode.json'", "[bool]$state.wanted", "[bool]$state.applied", "-not [bool]$state.suspended", "popup-suppressed reason=quiet-inactive", "popup-auto-closed reason=quiet-inactive"):
            self.assertIn(token, popup)
        self.assertLess(popup.index("if (-not (Test-QuietReminderActive))"), popup.index("[void]$form.Show()"))
        timer = popup[popup.index("$screenTimer.Add_Tick"):popup.index("$screenTimer.Start()")]
        self.assertIn("if (-not (Test-QuietReminderActive))", timer)
        self.assertIn("$form.Close()", timer)
        self.assertIn("result=' + $script:popupResult", popup)

if __name__ == "__main__":
    unittest.main()
