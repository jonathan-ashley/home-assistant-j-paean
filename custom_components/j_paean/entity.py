"""Common device metadata and event-driven state updates."""
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity import Entity

from .const import DEVICE_NAME


class JPaeanEntity(Entity):
    _attr_should_poll = False
    _attr_has_entity_name = True

    def __init__(self, runtime, key: str, name: str) -> None:
        self.runtime = runtime
        self._attr_unique_id = f"{runtime.address}_{key}"
        self._attr_name = name
        self._attr_device_info = DeviceInfo(
            connections={("bluetooth", runtime.address)},
            name=DEVICE_NAME,
            model=DEVICE_NAME,
        )

    @property
    def available(self) -> bool:
        return self.runtime.available

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self.async_on_remove(async_dispatcher_connect(
            self.hass, self.runtime.signal, self.async_write_ha_state
        ))
