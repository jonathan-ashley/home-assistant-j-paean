"""Explicit connection and output-stop actions."""
from homeassistant.components.button import ButtonEntity
from homeassistant.exceptions import HomeAssistantError

from .controller import ControlError
from .entity import JPaeanEntity


async def async_setup_entry(hass, entry, async_add_entities):
    runtime = entry.runtime_data
    async_add_entities([ConnectButton(runtime), DisconnectButton(runtime), StopButton(runtime)])


class ConnectButton(JPaeanEntity, ButtonEntity):
    _attr_icon = "mdi:bluetooth-connect"

    def __init__(self, runtime):
        super().__init__(runtime, "connect", "Connect")

    @property
    def available(self) -> bool:
        # Connect is the sole way to request acquisition, even when advertisements
        # are temporarily absent (the existing acquisition path scans briefly).
        return self.runtime.controller.connection_state == "disconnected"

    async def async_press(self):
        try:
            await self.runtime.controller.connect()
        except ControlError as exc:
            raise HomeAssistantError(str(exc)) from exc


class DisconnectButton(JPaeanEntity, ButtonEntity):
    _attr_icon = "mdi:bluetooth-off"

    def __init__(self, runtime):
        super().__init__(runtime, "disconnect", "Disconnect")

    @property
    def available(self) -> bool:
        return self.runtime.controller.connection_state in (
            "connecting", "connected", "stopping", "error"
        )

    async def async_press(self):
        try:
            await self.runtime.controller.disconnect()
        except ControlError as exc:
            raise HomeAssistantError(str(exc)) from exc


class StopButton(JPaeanEntity, ButtonEntity):
    _attr_icon = "mdi:stop-circle-outline"

    def __init__(self, runtime):
        super().__init__(runtime, "stop_all", "Stop all")

    @property
    def available(self) -> bool:
        return self.runtime.controller.ready

    async def async_press(self):
        try:
            await self.runtime.controller.stop_all()
        except ControlError as exc:
            raise HomeAssistantError(str(exc)) from exc
