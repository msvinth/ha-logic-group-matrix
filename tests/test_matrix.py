"""Offline tests. Only HA's runtime boundary and the HC3 connection are faked."""

import asyncio
from importlib import import_module
from inspect import signature
import json
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock, call, patch


class FakeLight:
    async def async_get_last_extra_data(self):
        return None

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
            "homeassistant.helpers.restore_state",
            "homeassistant.util",
        )
    }
    modules["probatio"].Optional.side_effect = lambda key, **kwargs: key
    modules["probatio"].Required.side_effect = lambda key: key
    modules["homeassistant.config_entries"].ConfigEntry = dict
    modules["homeassistant.components.light"].LightEntity = FakeLight
    modules["homeassistant.helpers.restore_state"].RestoreEntity = object
    modules["homeassistant.helpers.restore_state"].RestoredExtraData = (
        lambda data: SimpleNamespace(as_dict=lambda: json.loads(json.dumps(data)))
    )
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
        with patch.object(integration.service, "async_register_platform_entity_service") as register:
            await integration.async_setup(hass, {})
        for action in register.call_args_list:
            handler = getattr(platform.MatrixLight, action.kwargs["func"])
            self.assertEqual(
                set(action.kwargs["schema"]), set(signature(handler).parameters) - {"self"}
            )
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
        type=f"com.fibaro.{kind}", endpoint_id=endpoint, enabled=True, dead=False,
        properties={"color": "2,2,2,0", "state": False, "value": 80},
        actions={"setColor": 1}, execute_action=Mock(),
    )


class MatrixTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.hub = Mock(hub_serial="HC3")
        self.led = device(120, "colorController", 1)
        self.queue = platform.HubQueue()
        self.light = platform.MatrixLight(self.hub, self.led, "light.room", True, self.queue)
        self.hass = SimpleNamespace(
            loop=asyncio.get_running_loop(),
            is_stopping=False,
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
        self.clock = self.enterContext(patch.object(platform, "time", return_value=1000))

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
        self.assertTrue(all(l._queue is lights[0]._queue for l in lights))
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

    async def test_modes_are_independent_and_skip_duplicate_writes(self):
        await self.light.async_set_backlight((0, 0, 255), "active", brightness=40)
        self.assertEqual(self.light._attr_brightness, 2)
        await self.light.async_set_backlight((0, 0, 40), "active")
        await self.light.async_set_backlight((4, 2, 2), "passive")
        await self.light.async_set_backlight((4, 2, 2), "passive")
        await self.light.async_set_backlight((4, 2, 2))
        await self.light.async_set_backlight((0, 255, 0), "direct", brightness=0)
        self.assertEqual(self.led.execute_action.call_args_list, [
            call("setColor", ["0", "0", "40", "32"]),
            call("setColor", ["4", "2", "2", "64"]),
            call("setColor", ["4", "2", "2", "0"]),
            call("setColor", ["0", "0", "0", "0"]),
        ])
        self.assertFalse(self.light._attr_is_on)
        self.light._extended = False
        with self.assertRaises(ValueError):
            await self.light.async_set_backlight((2, 2, 2), "active")

    async def test_overlapping_overrides_restore_latest_queued_settings(self):
        await self.light.async_override((80, 0, 0), key="door", priority=40)
        await self.light.async_override((0, 0, 50), key="alert", priority=80,
                                        duration=20, interval=0.4)
        self.led.execute_action.assert_called_with("setColor", ["0", "0", "50", "148"])
        await self.light.async_set_backlight((1, 1, 1), "passive")
        await self.light.async_set_backlight((3, 3, 3), "passive")
        await self.light.async_set_backlight((0, 4, 0), "active")
        await self.light.async_override((60, 0, 0), key="door", priority=40)
        self.assertEqual(self.led.execute_action.call_count, 2)
        await self.timers[-1][1](None)
        self.led.execute_action.assert_called_with("setColor", ["60", "0", "0", "0"])
        await self.light.async_clear_override("door")
        self.assertEqual(self.led.execute_action.call_args_list[3:], [
            call("setColor", ["0", "4", "0", "32"]),
            call("setColor", ["3", "3", "3", "64"]),
            call("setColor", ["3", "3", "3", "0"]),
        ])

    async def test_hidden_expiry_and_tied_priority(self):
        await self.light.async_override((9, 0, 0), key="a", duration=10)
        await self.light.async_override((0, 9, 0), key="b", duration=20)
        await self.light.async_turn_off()
        self.assertEqual(self.light._attr_rgb_color, (0, 255, 0))
        self.clock.return_value += 10
        await self.timers[-1][1](None)
        self.assertEqual(self.led.execute_action.call_count, 2)
        await self.light.async_clear_override("b")
        self.assertFalse(self.light._attr_is_on)

    async def test_simple_override_can_be_cleared_without_options(self):
        await self.light.async_override((0, 255, 0), brightness=5)
        await self.light.async_set_backlight((10, 10, 10))
        self.led.execute_action.assert_called_once_with("setColor", ["0", "5", "0", "0"])
        await self.light.async_clear_override()
        self.led.execute_action.assert_called_with("setColor", ["10", "10", "10", "0"])
        self.assertNotIn("matrix_override", self.light._attr_extra_state_attributes)

    async def test_failed_expiry_retries_without_overwriting_new_commands(self):
        await self.light.async_override((10, 30, 0), duration=5)
        self.clock.return_value += 5
        self.led.execute_action.side_effect = OSError("Disconnected")
        with self.assertLogs(platform.__name__, level="WARNING"):
            await self.timers[0][1](None)
        delay, retry = self.timers[-1]
        self.assertEqual(delay, 10)
        self.led.execute_action.side_effect = None
        await self.light.async_override((1, 2, 3))
        await retry(None)
        self.led.execute_action.assert_called_with("setColor", ["1", "2", "3", "0"])

    async def test_recover_after_restart_without_replaying_stale_colors(self):
        await self.light.async_override((60, 0, 0), duration=30)
        await self.light.async_set_backlight((4, 4, 4), "direct")
        saved = self.light.extra_restore_state_data
        self.hass.is_stopping = True
        await self.light.async_will_remove_from_hass()
        self.hass.is_stopping = False
        self.led.properties["color"] = "60,0,0,0"
        self.clock.return_value += 45
        fresh = platform.MatrixLight(self.hub, self.led, "light.room", True, self.queue)
        fresh.hass = self.hass
        fresh.async_get_last_extra_data = AsyncMock(return_value=saved)
        await fresh.async_added_to_hass()
        self.assertEqual(self.timers[-1][0], 0)
        await self.timers[-1][1](None)
        self.led.execute_action.assert_called_with("setColor", ["4", "4", "4", "0"])
        self.led.properties["color"] = "0,0,7,0"
        other = platform.MatrixLight(self.hub, self.led, "light.room", True, self.queue)
        other.hass = self.hass
        other.async_get_last_extra_data = AsyncMock(return_value=saved)
        await other.async_added_to_hass()
        self.assertEqual(other._attr_rgb_color, (0, 0, 255))
        self.assertIsNone(other._cancel)

    async def test_hub_paces_writes_across_buttons(self):
        other = device(122, "colorController", 2)
        with patch.object(platform, "monotonic", return_value=10), \
                patch.object(platform.asyncio, "sleep", new_callable=AsyncMock) as sleep:
            await asyncio.gather(
                self.queue.send(self.hass, self.led, (3, 3, 3, 0)),
                self.queue.send(self.hass, other, (0, 0, 3, 64)),
            )
        self.assertAlmostEqual(sleep.await_args.args[0], 0.1)
        other.execute_action.assert_called_once_with("setColor", ["0", "0", "3", "64"])
