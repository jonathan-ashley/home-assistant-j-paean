"""Three command-state percentage entities."""
from homeassistant.components.number import NumberEntity, NumberMode
from homeassistant.const import PERCENTAGE
from homeassistant.exceptions import HomeAssistantError

from .const import CHANNEL_NAMES
from .controller import ControlError
from .entity import JPaeanEntity


async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities([ChannelNumber(entry.runtime_data, i) for i in range(3)])


class ChannelNumber(JPaeanEntity, NumberEntity):
    _attr_native_min_value = 0
    _attr_native_max_value = 100
    _attr_native_step = 1
    _attr_native_unit_of_measurement = PERCENTAGE
    _attr_mode = NumberMode.SLIDER
    _attr_icon = "mdi:tune"

    def __init__(self, runtime, channel):
        super().__init__(runtime, f"channel_{channel + 1}", CHANNEL_NAMES[channel])
        self.channel = channel

    @property
    def available(self) -> bool:
        # Discovery/advertising is not an active command session.
        return self.runtime.controller.ready

    @property
    def native_value(self):
        levels = self.runtime.controller.levels
        return None if levels is None else levels[self.channel]

    async def async_set_native_value(self, value: float) -> None:
        try:
            await self.runtime.controller.set_level(self.channel, value)
        except (ControlError, ValueError) as exc:
            raise HomeAssistantError(str(exc)) from exc
