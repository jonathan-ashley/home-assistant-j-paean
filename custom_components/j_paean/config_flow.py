"""User-confirmed Bluetooth discovery for J-Paean."""
import voluptuous as vol

from homeassistant import config_entries
from homeassistant.components import bluetooth
from homeassistant.const import CONF_ADDRESS

from .const import DEVICE_NAME, DOMAIN


class JPaeanConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Configure a device from the connectable Bluetooth discovery cache."""
    VERSION = 1

    def __init__(self):
        self._address = None

    async def async_step_bluetooth(self, discovery_info):
        if not discovery_info.connectable or discovery_info.name != DEVICE_NAME:
            return self.async_abort(reason="not_supported")
        self._address = discovery_info.address.upper()
        await self.async_set_unique_id(self._address)
        self._abort_if_unique_id_configured()
        self.context["title_placeholders"] = {"address": self._address}
        return await self.async_step_confirm()

    async def async_step_confirm(self, user_input=None):
        if user_input is not None:
            return self.async_create_entry(
                title=DEVICE_NAME, data={CONF_ADDRESS: self._address}
            )
        return self.async_show_form(
            step_id="confirm",
            data_schema=vol.Schema({}),
            description_placeholders={"address": self._address},
        )

    async def async_step_user(self, user_input=None):
        """Choose a matching advertised device; do not connect during discovery."""
        devices = {
            info.address.upper(): f"{DEVICE_NAME} ({info.address.upper()})"
            for info in bluetooth.async_discovered_service_info(self.hass, connectable=True)
            if info.name == DEVICE_NAME
        }
        configured = {entry.unique_id for entry in self._async_current_entries()}
        devices = {address: label for address, label in devices.items() if address not in configured}
        if not devices:
            return self.async_abort(reason="no_devices")
        if user_input is not None and user_input[CONF_ADDRESS] in devices:
            self._address = user_input[CONF_ADDRESS]
            await self.async_set_unique_id(self._address)
            self._abort_if_unique_id_configured()
            return await self.async_step_confirm()
        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema({vol.Required(CONF_ADDRESS): vol.In(devices)}),
            errors={"base": "not_supported"} if user_input is not None else {},
        )
