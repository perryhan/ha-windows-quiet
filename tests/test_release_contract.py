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
import io
import json
from pathlib import Path
import re
import subprocess
import sys
import types
from typing import Generic, TypeVar
import unittest
from unittest.mock import patch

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
    mod.ConfigEntry = type("ConfigEntry", (), {})
    mod.ConfigFlow = type("ConfigFlow", (), {})
    mod.ConfigFlowResult = dict
    mod.OptionsFlow = type("OptionsFlow", (), {})
    _module("homeassistant.core", HomeAssistant=sys.modules["homeassistant"].HomeAssistant, callback=lambda f: f)
    exc = _module("homeassistant.exceptions")
    exc.HomeAssistantError = type("HomeAssistantError", (Exception,), {})
    _module("homeassistant.const", PERCENTAGE="%", UnitOfTime=types.SimpleNamespace(SECONDS="s"))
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
    _module("homeassistant.components")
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
        self.assertEqual(ent.extra_state_attributes, {"status_text": "OFF"})

    async def test_quiet_switch_wraps_errors_without_refresh(self):
        error = QuietBridgeError("rejected")
        coord = live_coordinator()
        coord.bridge = FakeBridge(error)
        ent = switch.QuietSwitch(coord)
        with self.assertRaisesRegex(HomeAssistantError, "bridge: rejected"):
            await ent.async_turn_on()
        self.assertEqual(coord.refreshes, 0)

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
        self.assertEqual(manifest["version"], "0.5.0")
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
        self.assertIn("quiet-return-popup.ps1", required)
        self.assertNotIn("quiet-return-toast.ps1", required)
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


if __name__ == "__main__":
    unittest.main()
