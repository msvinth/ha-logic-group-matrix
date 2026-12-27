"""Offline tests. Only HA's runtime boundary and the HC3 connection are faked."""

import asyncio
from importlib import import_module
import json
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock, patch


class FakeLight:
    def async_on_remove(self, callback):
        self.unsubscribe = callback

    def async_write_ha_state(self):
        pass


def load_platform():
    modules = {
        name: Mock() for name in (
            "probatio", "pyfibaro.fibaro_device", "requests.exceptions",
            "homeassistant.components.fibaro", "homeassistant.components.light",
            "homeassistant.components.frontend", "homeassistant.components.http",
            "homeassistant.loader",
            "homeassistant.config_entries", "homeassistant.const", "homeassistant.core",
            "homeassistant.exceptions", "homeassistant.helpers",
            "homeassistant.helpers.entity_platform", "homeassistant.helpers.event",
            "homeassistant.util",
        )
    }
    modules["homeassistant.config_entries"].ConfigEntry = dict
    modules["homeassistant.components.light"].LightEntity = FakeLight
    modules["homeassistant.core"].callback = lambda fn: fn
    modules["homeassistant.exceptions"].ServiceValidationError = ValueError
    modules["homeassistant.exceptions"].HomeAssistantError = RuntimeError
    modules["requests.exceptions"].RequestException = OSError
    modules["homeassistant.util"].slugify = str.lower
    with patch.dict(sys.modules, modules):
        integration = import_module("custom_components.logic_group_matrix")
        return integration, import_module("custom_components.logic_group_matrix.light")


integration, platform = load_platform()


class PackagingTests(unittest.IsolatedAsyncioTestCase):
    async def test_marketplace_bundle_registers_its_own_row(self):
        folder = Path(integration.__file__).parent
        manifest = json.loads((folder / "manifest.json").read_text())
        hass = SimpleNamespace(http=AsyncMock())
        integration.async_get_loaded_integration.return_value.version = manifest["version"]
        await integration.async_setup(hass, {})
        route, path = integration.StaticPathConfig.call_args.args
        self.assertEqual(Path(path), folder / "matrix-entity-row.js")
        self.assertTrue(Path(path).is_file())
        hass.http.async_register_static_paths.assert_awaited_once_with(
            [integration.StaticPathConfig.return_value]
        )
        integration.add_extra_js_url.assert_called_once_with(
            hass, f"{route}?v={manifest['version']}"
        )


def device(number, kind, endpoint=0):
    return SimpleNamespace(
        fibaro_id=number, parent_fibaro_id=100, name=f"Example {number}",
        type=f"com.fibaro.{kind}", endpoint_id=endpoint, enabled=True,
        properties={"color": "2,2,2,0", "state": False, "value": 80},
        actions={"setColor": 1}, execute_action=Mock(),
    )


class MatrixTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.hub = Mock(hub_serial="HC3")
        self.led = device(120, "colorController", 1)
        self.light = platform.MatrixLight(self.hub, self.led, "light.room", True)
        self.hass = SimpleNamespace(
            loop=asyncio.get_running_loop(),
            async_add_executor_job=AsyncMock(side_effect=lambda fn, *args: fn(*args)),
        )
        self.light.hass = self.hass
        await self.light.async_added_to_hass()
        self.change = self.hub.register.call_args.args[1]
        self.timers = []

        def schedule(hass, seconds, callback):
            self.timers.append((seconds, callback))
            return Mock()

        self.enterContext(patch.object(platform, "async_call_later", schedule))

    async def test_discovery_ignores_base_and_remote_and_rejects_duplicates(self):
        parent = device(100, "zwaveDevice")
        parent.properties = {"zwaveCompany": "Logic Group",
                             "parameters": [{"id": 10, "lastReportedValue": 1}]}
        children = [device(i + 300, "colorController", i) for i in (3, 1, 0, 4, 2)]
        devices = [parent, *children, device(340, "remoteController", 2),
                   device(350, "multilevelSwitch", 5)]
        self.hub.get_all_devices.return_value = devices
        registry = platform.er.async_get.return_value
        registry.async_get_entity_id.return_value = "light.room"
        lights = []
        await platform.async_setup_entry(
            self.hass, SimpleNamespace(runtime_data=self.hub), lights.extend
        )
        registry.async_get_entity_id.assert_called_with("light", "fibaro", "hc3.350")
        self.assertEqual([l._led.fibaro_id for l in lights], [301, 302, 303, 304])
        self.assertEqual(
            [light._attr_icon for light in lights],
            [f"lgmatrix:button-{n}" for n in range(1, 5)],
        )
        self.assertTrue(all(l._extended for l in lights))
        self.assertEqual(platform.discover(devices[:-1]), [])
        self.assertEqual(platform.discover(devices + [children[0]]), [])
        parent.properties["zwaveCompany"] = "Other"
        self.assertEqual(platform.discover(devices), [])

    async def test_rgb_drives_state_not_switch_or_level(self):
        self.assertTrue(self.light._attr_is_on)
        self.assertEqual(self.light._attr_brightness, 2)
        self.assertEqual(self.light._attr_rgb_color, (255, 255, 255))
        self.led.properties["color"] = "0,32,64,0"
        await asyncio.to_thread(self.change, self.led)
        await asyncio.sleep(0)
        self.assertEqual(self.light._attr_brightness, 64)
        self.assertEqual(self.light._attr_rgb_color, (0, 128, 255))
        await self.light.async_turn_on(brightness=128)
        self.led.execute_action.assert_called_with("setColor", ["0", "64", "128", "0"])
        await self.light.async_turn_off()
        self.led.execute_action.assert_called_with("setColor", ["0"] * 4)
        self.assertFalse(self.light._attr_is_on)
        await self.light.async_turn_on()
        self.led.execute_action.assert_called_with("setColor", ["0", "64", "128", "0"])

    async def test_blink_restore_and_supersession(self):
        await self.light.async_blink((127, 0, 0), 0.4, 3)
        self.led.execute_action.assert_called_with("setColor", ["127", "0", "0", "148"])
        duration, finish = self.timers[0]
        self.assertEqual(duration, 3)
        await self.light.async_blink((0, 0, 40), 0.5, 5)
        await finish(None)
        self.assertEqual(self.led.execute_action.call_count, 2)
        await self.timers[1][1](None)
        self.led.execute_action.assert_called_with("setColor", ["2", "2", "2", "0"])
        await self.light.async_turn_on(effect="Blink")
        await self.light.async_turn_on(rgb_color=(0, 255, 0), brightness=70)
        await self.timers[2][1](None)
        self.led.execute_action.assert_called_with("setColor", ["0", "70", "0", "0"])

    async def test_push_overrides_pending_restore_and_removal_stops_blink(self):
        await self.light.async_blink((64, 0, 0), 0.5, 5)
        self.led.properties["color"] = "64,0,0,149"
        self.change(self.led)
        await asyncio.sleep(0)
        self.led.properties["color"] = "0,64,0,0"
        self.change(self.led)
        await asyncio.sleep(0)
        await self.timers[0][1](None)
        self.assertEqual(self.led.execute_action.call_count, 1)
        await self.light.async_blink((70, 0, 0), 0.5, 5)
        await self.light.async_will_remove_from_hass()
        self.led.execute_action.assert_called_with("setColor", ["0", "64", "0", "0"])

    async def test_invalid_color_or_missing_extended_control_never_sends_blink(self):
        self.light._extended = False
        with self.assertRaises(ValueError):
            await self.light.async_blink((64, 0, 0), 0.4, 5)
        self.led.execute_action.assert_not_called()
        self.led.properties["color"] = "0,0,256,0"
        with self.assertLogs(platform.__name__, level="WARNING"):
            self.change(self.led)
            await asyncio.sleep(0)
        self.assertFalse(self.light._attr_available)

    async def test_failed_command_does_not_publish_or_cancel_restore(self):
        await self.light.async_blink((127, 0, 0), 0.4, 5)
        self.led.execute_action.side_effect = OSError("Not connected")
        with self.assertRaises(RuntimeError):
            await self.light.async_turn_off()
        self.assertEqual(self.light._attr_effect, "Blink")
        self.led.execute_action.side_effect = None
        await self.timers[0][1](None)
        self.led.execute_action.assert_called_with("setColor", ["2", "2", "2", "0"])
