"""Select a loaded Fibaro hub. No additional login is needed."""

from typing import Any

import probatio as vol

from homeassistant.config_entries import ConfigFlow, ConfigFlowResult

from . import DOMAIN
from .matrix import discover


class MatrixConfigFlow(ConfigFlow, domain=DOMAIN):
    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        hubs = {
            hub.entry_id: hub
            for hub in self.hass.config_entries.async_loaded_entries("fibaro")
        }
        if not hubs:
            return self.async_abort(reason="no_hub")
        if user_input is not None:
            hub = hubs.get(user_input["hub"])
            if hub is None:
                return self.async_abort(reason="no_hub")
            await self.async_set_unique_id(hub.entry_id)
            self._abort_if_unique_id_configured()
            if not discover(hub.runtime_data.get_all_devices()):
                return self.async_abort(reason="no_matrix")
            return self.async_create_entry(title=hub.title, data={"hub": hub.entry_id})

        choices = {key: hub.title for key, hub in hubs.items()}
        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema({vol.Required("hub"): vol.In(choices)}),
        )
