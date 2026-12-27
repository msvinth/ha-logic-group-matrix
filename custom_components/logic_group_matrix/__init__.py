"""Use an existing Home Assistant Fibaro entry for MATRIX indicators."""

from pathlib import Path
from typing import Any

import probatio as vol

from homeassistant.components.fibaro import FibaroController
from homeassistant.components.frontend import add_extra_js_url
from homeassistant.components.http import StaticPathConfig
from homeassistant.config_entries import ConfigEntry, ConfigEntryState
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryError, ConfigEntryNotReady
from homeassistant.helpers import config_validation as cv, service
from homeassistant.loader import async_get_loaded_integration

DOMAIN = "logic_group_matrix"
PLATFORMS = (Platform.LIGHT,)
CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)
MatrixEntry = ConfigEntry[FibaroController]
RGB_COLOR = vol.All(vol.Coerce(tuple), vol.ExactSequence((cv.byte,) * 3))
INTERVAL = vol.All(vol.Coerce(float), vol.In([i / 10 for i in range(1, 16)]))
COLOR_FIELDS = {
    vol.Required("rgb_color"): RGB_COLOR,
    vol.Optional("brightness"): cv.byte,
}
KEY = vol.Optional("key", default="default")


async def async_setup(hass: HomeAssistant, config: dict[str, Any]) -> bool:
    # Serve only the row, once per integration rather than once per hub.
    row = Path(__file__).with_name("matrix-entity-row.js")
    url = f"/{DOMAIN}/{row.name}"
    await hass.http.async_register_static_paths(
        [StaticPathConfig(url, str(row), cache_headers=False)]
    )
    version = async_get_loaded_integration(hass, DOMAIN).version
    add_extra_js_url(hass, f"{url}?v={version}")

    actions = {
        "blink": {
            vol.Required("rgb_color"): RGB_COLOR,
            vol.Optional("interval", default=0.5): INTERVAL,
            vol.Optional("duration", default=5): vol.All(
                vol.Coerce(int), vol.Range(min=1, max=300)
            ),
        },
        "set_backlight": {
            **COLOR_FIELDS,
            vol.Optional("mode", default="direct"): vol.In(["direct", "active", "passive"]),
        },
        "override": {
            **COLOR_FIELDS,
            KEY: cv.slug,
            vol.Optional("priority", default=50): vol.All(
                vol.Coerce(int), vol.Range(min=0, max=100)
            ),
            vol.Optional("duration"): vol.All(vol.Coerce(int), vol.Range(min=1)),
            vol.Optional("interval"): INTERVAL,
        },
        "clear_override": {KEY: cv.slug},
    }
    for name, schema in actions.items():
        service.async_register_platform_entity_service(
            hass, DOMAIN, name, entity_domain=Platform.LIGHT,
            func=f"async_{name}", schema=schema,
        )
    return True


async def async_setup_entry(hass: HomeAssistant, entry: MatrixEntry) -> bool:
    source = hass.config_entries.async_get_entry(entry.data["hub"])
    if source is None or source.domain != "fibaro":
        raise ConfigEntryError("Fibaro hub removed. Add the Matrix integration again.")
    if source.state is not ConfigEntryState.LOADED:
        raise ConfigEntryNotReady("Waiting for the Fibaro hub")

    @callback
    def hub_changed() -> None:
        if source.state is ConfigEntryState.UNLOAD_IN_PROGRESS and not hass.is_stopping:
            hass.config_entries.async_schedule_reload(entry.entry_id)

    entry.runtime_data = source.runtime_data
    entry.async_on_unload(source.async_on_state_change(hub_changed))
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: MatrixEntry) -> bool:
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
