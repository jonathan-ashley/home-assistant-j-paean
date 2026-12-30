"""Stop-all action."""
from homeassistant.components.button import ButtonEntity
from homeassistant.exceptions import HomeAssistantError

from .controller import ControlError
from .entity import JPaeanEntity


async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities([StopButton(entry.runtime_data)])


class StopButton(JPaeanEntity, ButtonEntity):
    _attr_icon = "mdi:stop-circle-outline"

    def __init__(self, runtime):
        super().__init__(runtime, "stop_all", "Stop all")

    @property
    def available(self) -> bool:
        # Stop must be callable during pending connection acquisition.
        return True

    async def async_press(self):
        try:
            await self.runtime.controller.stop_all()
        except ControlError as exc:
            raise HomeAssistantError(str(exc)) from exc
