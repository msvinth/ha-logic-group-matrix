"""Matrix backlights powered by the built-in Fibaro push connection."""

import asyncio
from collections.abc import Callable
from dataclasses import replace
from datetime import datetime
import logging
from time import monotonic, time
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
from homeassistant.helpers.restore_state import RestoreEntity, RestoredExtraData
from homeassistant.util import slugify

from . import MatrixEntry
from .indicator import ACTIVE, MODES, PASSIVE, Indicator, Override
from .matrix import RGB, Color, blink_control, discover, parse_color, scale

_LOGGER = logging.getLogger(__name__)
PARALLEL_UPDATES = 2
BLINK = "Blink"


class HubQueue:
    """Serialize LED requests to one hub, including timed restores."""

    def __init__(self) -> None:
        self._lock = asyncio.Lock()
        self._next = 0.0

    async def send(self, hass: HomeAssistant, led: DeviceModel, color: Color) -> None:
        async with self._lock:
            if (delay := self._next - monotonic()) > 0:
                await asyncio.sleep(delay)
            self._next = monotonic() + 0.1
            try:
                await hass.async_add_executor_job(
                    led.execute_action, "setColor", [str(n) for n in color]
                )
            except RequestException as err:
                raise HomeAssistantError(f"Unable to set {led.name}") from err


async def async_setup_entry(
    hass: HomeAssistant,
    entry: MatrixEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    controller = entry.runtime_data
    registry = er.async_get(hass)
    queue = HubQueue()
    lights = []
    for matrix in discover(controller.get_all_devices()):
        unique_id = f"{slugify(controller.hub_serial)}.{matrix.dimmer.fibaro_id}"
        dimmer = registry.async_get_entity_id("light", "fibaro", unique_id)
        if not dimmer:
            _LOGGER.warning("No registered Fibaro light for dimmer %s", unique_id)
        lights.extend(
            MatrixLight(controller, led, dimmer, matrix.extended, queue)
            for led in matrix.buttons
        )
    async_add_entities(lights)


class MatrixLight(LightEntity, RestoreEntity):
    _attr_should_poll = False
    _attr_has_entity_name = True
    _attr_color_mode = ColorMode.RGB
    _attr_supported_color_modes = {ColorMode.RGB}

    def __init__(
        self,
        hub: FibaroController,
        led: DeviceModel,
        dimmer: str | None,
        extended: bool,
        queue: HubQueue,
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
        self._queue = queue
        self._indicator = Indicator()
        self._reported: Color | None = None
        self._echoes: dict[Color, float] = {}
        self._last: RGB = (255, 255, 255)
        self._cancel: Callable[[], None] | None = None
        self._removed = False

    @property
    def extra_restore_state_data(self) -> RestoredExtraData:
        return RestoredExtraData(self._indicator.snapshot())

    async def async_added_to_hass(self) -> None:
        self._removed = False
        loop = self.hass.loop
        stored = await self.async_get_last_extra_data()
        if stored is not None and self._extended:
            try:
                self._indicator = Indicator.restore(stored.as_dict())
            except (KeyError, TypeError, ValueError) as err:
                _LOGGER.warning("Invalid saved LED state for %s: %s", self._led.name, err)

        def changed(device: DeviceModel) -> None:
            loop.call_soon_threadsafe(self._read, device.properties.get("color"), device.dead)

        self.async_on_remove(self._hub.register(self._led.fibaro_id, changed))
        self._read(self._led.properties.get("color"), self._led.dead, initial=True)
        self._schedule()

    @callback
    def _read(self, raw: object, dead: bool, initial: bool = False) -> None:
        if self._removed:
            return
        try:
            color = parse_color(raw)
        except ValueError as err:
            _LOGGER.warning("Invalid color for %s: %s", self._led.name, err)
            self._attr_available = False
        else:
            self._attr_available = not dead
            echo = self._echoes.pop(color, 0) > monotonic()
            if not echo and (initial or self._reported != color):
                if self._extended and color[3] == ACTIVE:
                    self._indicator = replace(self._indicator, active=color[:3])
                elif self._extended and color[3] == PASSIVE:
                    self._indicator = replace(self._indicator, passive=color[:3], base=color)
                elif color != self._indicator.visible:
                    self._clear_timer()
                    self._indicator = replace(
                        self._indicator, base=color, overrides=(), pending=0
                    )
            self._reported = color
            self._show()
            if not initial and self._attr_available and not self._cancel:
                self._schedule()
        if not initial:
            self.async_write_ha_state()

    def _show(self) -> None:
        state = self._indicator
        color = state.visible
        rgb = color[:3]
        self._attr_brightness = max(rgb)
        self._attr_is_on = bool(self._attr_brightness)
        self._attr_rgb_color = scale(rgb, 255)
        blinking = self._extended and bool(color[3] & 0x80)
        if any(state.base[:3]) and not state.base[3] & 0x80:
            self._last = state.base[:3]
        if self._extended:
            self._attr_effect = BLINK if blinking else "off"
        attributes: dict[str, Any] = {
            "matrix_dimmer": self._dimmer,
            "matrix_button": self._led.endpoint_id,
            "matrix_interval": (color[3] & 15) / 10 if blinking else None,
        }
        if state.active is not None:
            attributes["matrix_active_rgb"] = state.active
        if state.passive is not None:
            attributes["matrix_passive_rgb"] = state.passive
        if (winner := state.winner) and winner.key:
            attributes["matrix_override"] = winner.key
        self._attr_extra_state_attributes = attributes

    async def _apply(self, target: Indicator, duration: int | None = None) -> None:
        for color in target.commands(self._indicator):
            # A slot command can be echoed after a subsequent direct command.
            now = monotonic()
            self._echoes = {c: t for c, t in self._echoes.items() if t > now}
            self._echoes[color] = float("inf")
            try:
                await self._queue.send(self.hass, self._led, color)
            finally:
                if color in self._echoes:
                    self._echoes[color] = monotonic() + 3
        if duration is not None:
            # Start the duration after queueing, not when a group action began.
            item = replace(target.overrides[-1], expires=time() + duration)
            target = target.put(item)
        self._indicator = target if target.overrides else replace(target, pending=0)
        self._show()
        self._schedule()
        if not self._removed:
            self.async_write_ha_state()

    def _clear_timer(self) -> None:
        if self._cancel is not None:
            self._cancel()
            self._cancel = None

    def _schedule(self, retry_delay: int = 0) -> None:
        self._clear_timer()
        deadlines = [o.expires for o in self._indicator.overrides if o.expires is not None]
        if not deadlines or self._removed or not self._attr_available:
            return
        deadline = min(deadlines)

        async def finish(_: datetime) -> None:
            async with self._lock:
                if self._cancel is cancel and not self._removed:
                    self._cancel = None
                    if not self._attr_available:
                        return
                    try:
                        await self._apply(self._indicator.expire(max(time(), deadline)))
                    except HomeAssistantError as err:
                        delay = min(300, retry_delay * 2 or 10)
                        _LOGGER.warning("%s; retrying restore in %s seconds", err, delay)
                        self._schedule(delay)

        cancel = async_call_later(self.hass, max(retry_delay, deadline - time()), finish)
        self._cancel = cancel

    def _require_extended(self) -> None:
        if not self._extended:
            raise ServiceValidationError("Matrix parameter 10 must be set to 1")

    async def async_set_backlight(
        self, rgb_color: RGB, mode: str = "direct", brightness: int | None = None
    ) -> None:
        if mode != "direct":
            self._require_extended()
        rgb = rgb_color if brightness is None else scale(rgb_color, brightness)
        async with self._lock:
            await self._apply(self._indicator.set_color(rgb, MODES[mode]))

    async def async_override(
        self,
        rgb_color: RGB,
        key: str = "default",
        priority: int = 50,
        duration: int | None = None,
        brightness: int | None = None,
        interval: float | None = None,
    ) -> None:
        rgb = rgb_color if brightness is None else scale(rgb_color, brightness)
        async with self._lock:
            await self._override(key, rgb, priority, duration, interval)

    async def async_clear_override(self, key: str = "default") -> None:
        async with self._lock:
            await self._apply(self._indicator.clear(key))

    async def async_turn_on(self, **kwargs: Any) -> None:
        async with self._lock:
            rgb = kwargs.get("rgb_color", self._last)
            if "brightness" in kwargs:
                rgb = scale(rgb, kwargs["brightness"])
            effect = kwargs.get("effect", "off")
            if effect == BLINK:
                await self._override(None, rgb, 101, 5, 0.5)
            elif effect == "off":
                target = self._indicator.clear(None)
                if target == self._indicator or set(kwargs) != {"effect"}:
                    target = target.set_color(rgb, 0)
                await self._apply(target)
            else:
                raise ServiceValidationError(f"Unknown Matrix effect: {effect}")

    async def async_turn_off(self, **kwargs: Any) -> None:
        async with self._lock:
            await self._apply(self._indicator.clear(None).set_color((0, 0, 0), 0))

    async def async_blink(
        self, rgb_color: RGB, interval: float, duration: int
    ) -> None:
        async with self._lock:
            await self._override(None, rgb_color, 101, duration, interval)

    async def _override(
        self, key: str | None, rgb: RGB, priority: int, duration: int | None,
        interval: float | None,
    ) -> None:
        self._require_extended()
        if interval is not None and not any(rgb):
            raise ServiceValidationError("Blink requires a non-black color")
        control = blink_control(interval) if interval is not None else 0
        item = Override(key, (*rgb, control), priority, None)
        await self._apply(self._indicator.put(item), duration)

    async def async_will_remove_from_hass(self) -> None:
        self._removed = True
        async with self._lock:
            self._clear_timer()
            if self._indicator.overrides and not self.hass.is_stopping:
                await self._apply(replace(self._indicator, overrides=()))
