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


async def async_setup(hass: HomeAssistant, config: dict[str, Any]) -> bool:
    # Serve only the row, once per integration rather than once per hub.
    row = Path(__file__).with_name("matrix-entity-row.js")
    url = f"/{DOMAIN}/{row.name}"
    await hass.http.async_register_static_paths(
        [StaticPathConfig(url, str(row), cache_headers=False)]
    )
    version = async_get_loaded_integration(hass, DOMAIN).version
    add_extra_js_url(hass, f"{url}?v={version}")

    service.async_register_platform_entity_service(
        hass,
        DOMAIN,
        "blink",
        entity_domain=Platform.LIGHT,
        func="async_blink",
        schema={
            vol.Required("rgb_color"): vol.All(
                vol.Coerce(tuple), vol.ExactSequence((cv.byte,) * 3)
            ),
            vol.Optional("interval", default=0.5): vol.All(
                vol.Coerce(float), vol.In([i / 10 for i in range(1, 16)])
            ),
            vol.Optional("duration", default=5): vol.All(
                vol.Coerce(int), vol.Range(min=1, max=300)
            ),
        },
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
