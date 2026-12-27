"""ZDB5100 endpoint discovery and LED wire format."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
import logging
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from pyfibaro.fibaro_device import DeviceModel

_LOGGER = logging.getLogger(__name__)
RGB = tuple[int, int, int]
Color = tuple[int, int, int, int]
OFF: Color = (0, 0, 0, 0)


@dataclass(frozen=True)
class Matrix:
    buttons: list[DeviceModel]
    dimmer: DeviceModel
    extended: bool


def discover(devices: list[DeviceModel]) -> list[Matrix]:
    """Match by parent and endpoint, never by room, name or consecutive IDs."""
    groups: dict[int, list[DeviceModel]] = defaultdict(list)
    parents = {
        d.fibaro_id: d for d in devices
        if d.enabled and d.properties.get("zwaveCompany") == "Logic Group"
        and d.type == "com.fibaro.zwaveDevice"
    }
    for device in devices:
        if device.parent_fibaro_id not in parents or not device.enabled:
            continue
        if (
            device.type == "com.fibaro.colorController"
            and device.endpoint_id in (1, 2, 3, 4)
            and "setColor" in device.actions
        ) or (
            device.type == "com.fibaro.multilevelSwitch" and device.endpoint_id == 5
        ):
            groups[device.parent_fibaro_id].append(device)

    result = []
    for parent_id, children in groups.items():
        children.sort(key=lambda d: d.endpoint_id)
        if [d.endpoint_id for d in children] != [1, 2, 3, 4, 5]:
            _LOGGER.warning("Skipping incomplete or ambiguous endpoints on %s", parent_id)
            continue
        parameters = parents[parent_id].properties.get("parameters") or []
        extended = any(
            p.get("id") == 10 and p.get("lastReportedValue", p.get("value")) in (1, "1")
            for p in parameters
        )
        result.append(Matrix(children[:4], children[4], extended))
    return result


def parse_color(raw: object) -> Color:
    if not isinstance(raw, str):
        raise ValueError(f"Expected a Fibaro color string, got {raw!r}")
    red, green, blue, control = (int(part) for part in raw.split(","))
    if not all(0 <= n <= 255 for n in (red, green, blue, control)):
        raise ValueError(f"Out of range Fibaro color: {raw!r}")
    return red, green, blue, control


def scale(rgb: RGB, level: int) -> RGB:
    """Normalize to an HA color at 255 or scale to the requested wire intensity."""
    peak = max(rgb)
    if not peak:
        return 0, 0, 0
    r, g, b = rgb
    return round(r * level / peak), round(g * level / peak), round(b * level / peak)


def blink_control(interval: float) -> int:
    ticks = round(interval * 10)
    if not 1 <= ticks <= 15 or interval != ticks / 10:
        raise ValueError("Blink interval must be 0.1 to 1.5 s in steps of 0.1")
    return 0x80 | 0x10 | ticks
