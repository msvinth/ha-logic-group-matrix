"""Matrix backlights powered by the built-in Fibaro push connection."""

import asyncio
from collections.abc import Callable
from datetime import datetime
import logging
from typing import Any

from pyfibaro.fibaro_device import DeviceModel
from requests.exceptions import RequestException

from homeassistant.components.fibaro import FibaroController
from homeassistant.components.light import ColorMode, LightEntity, LightEntityFeature
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.event import async_call_later
from homeassistant.util import slugify

from . import MatrixEntry
from .matrix import OFF, RGB, Color, blink_control, discover, parse_color, scale

_LOGGER = logging.getLogger(__name__)
PARALLEL_UPDATES = 2
BLINK = "Blink"


async def async_setup_entry(
    hass: HomeAssistant,
    entry: MatrixEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    controller = entry.runtime_data
    registry = er.async_get(hass)
    lights = []
    for matrix in discover(controller.get_all_devices()):
        unique_id = f"{slugify(controller.hub_serial)}.{matrix.dimmer.fibaro_id}"
        dimmer = registry.async_get_entity_id("light", "fibaro", unique_id)
        if not dimmer:
            _LOGGER.warning("No registered Fibaro light for dimmer %s", unique_id)
        lights.extend(
            MatrixLight(controller, led, dimmer, matrix.extended)
            for led in matrix.buttons
        )
    async_add_entities(lights)


class MatrixLight(LightEntity):
    _attr_should_poll = False
    _attr_has_entity_name = True
    _attr_color_mode = ColorMode.RGB
    _attr_supported_color_modes = {ColorMode.RGB}

    def __init__(
        self, hub: FibaroController, led: DeviceModel, dimmer: str | None, extended: bool
    ) -> None:
        self._hub = hub
        self._led = led
        self._extended = extended
        self._attr_name = f"Backlight {led.endpoint_id}"
        self._attr_icon = f"lgmatrix:button-{led.endpoint_id}"
        self._attr_unique_id = f"{hub.hub_serial}_{led.fibaro_id}"
        self._attr_device_info = hub.get_device_info(led)
        self._dimmer = dimmer
        if extended:
            self._attr_supported_features = LightEntityFeature.EFFECT
            self._attr_effect_list = ["off", BLINK]
        self._lock = asyncio.Lock()
        self._color = OFF
        self._last: RGB = (255, 255, 255)
        self._restore: Color | None = None
        self._cancel: Callable[[], None] | None = None
        self._removed = False

    async def async_added_to_hass(self) -> None:
        loop = self.hass.loop

        def changed(device: DeviceModel) -> None:
            loop.call_soon_threadsafe(self._read, device)

        self.async_on_remove(self._hub.register(self._led.fibaro_id, changed))
        self._read(self._led, initial=True)

    @callback
    def _read(self, device: DeviceModel, initial: bool = False) -> None:
        if self._removed:
            return
        try:
            color = parse_color(device.properties.get("color"))
        except ValueError as err:
            _LOGGER.warning("Invalid color for %s: %s", device.name, err)
            self._attr_available = False
        else:
            self._attr_available = device.properties.get("dead") not in (True, "true")
            if self._restore is not None and color != self._color:
                self._clear_timer()
            self._show(color)
        if not initial:
            self.async_write_ha_state()

    def _show(self, color: Color) -> None:
        self._color = color
        rgb = color[:3]
        self._attr_brightness = max(rgb)
        self._attr_is_on = bool(self._attr_brightness)
        self._attr_rgb_color = scale(rgb, 255)
        blinking = self._extended and bool(color[3] & 0x80)
        if self._attr_is_on and not blinking:
            self._last = rgb
        if self._extended:
            self._attr_effect = BLINK if blinking else "off"
        self._attr_extra_state_attributes = {
            "matrix_dimmer": self._dimmer,
            "matrix_button": self._led.endpoint_id,
            "matrix_interval": (color[3] & 15) / 10 if blinking else None,
        }

    async def _send(self, color: Color) -> None:
        try:
            await self.hass.async_add_executor_job(
                self._led.execute_action, "setColor", [str(n) for n in color]
            )
        except RequestException as err:
            raise HomeAssistantError(f"Unable to set {self._led.name}") from err
        self._clear_timer()
        self._show(color)
        if not self._removed:
            self.async_write_ha_state()

    def _clear_timer(self) -> None:
        if self._cancel is not None:
            self._cancel()
            self._cancel = None
        self._restore = None

    async def async_turn_on(self, **kwargs: Any) -> None:
        async with self._lock:
            rgb = kwargs.get("rgb_color", self._last)
            if "brightness" in kwargs:
                rgb = scale(rgb, kwargs["brightness"])
            effect = kwargs.get("effect", "off")
            if effect == BLINK:
                await self._start_blink(rgb, 0.5, 5)
            elif effect == "off":
                target = (*rgb, 0)
                if self._restore is not None and set(kwargs) == {"effect"}:
                    target = self._restore
                await self._send(target)
            else:
                raise ServiceValidationError(f"Unknown Matrix effect: {effect}")

    async def async_turn_off(self, **kwargs: Any) -> None:
        async with self._lock:
            await self._send(OFF)

    async def async_blink(
        self, rgb_color: RGB, interval: float, duration: int
    ) -> None:
        async with self._lock:
            await self._start_blink(rgb_color, interval, duration)

    async def _start_blink(self, rgb: RGB, interval: float, duration: int) -> None:
        if not self._extended:
            raise ServiceValidationError("Matrix parameter 10 must be set to 1")
        if not any(rgb):
            raise ServiceValidationError("Blink requires a non-black color")
        previous = self._restore or self._color
        control = blink_control(interval)
        await self._send((*rgb, control))
        self._restore = previous

        async def finish(_: datetime) -> None:
            async with self._lock:
                if self._cancel is cancel and self._restore is not None:
                    await self._send(self._restore)

        cancel = async_call_later(self.hass, duration, finish)
        self._cancel = cancel

    async def async_will_remove_from_hass(self) -> None:
        self._removed = True
        async with self._lock:
            if self._restore is not None:
                await self._send(self._restore)
