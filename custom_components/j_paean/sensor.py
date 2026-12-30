"""Program status and the shared preset definitions for the dashboard."""
from homeassistant.components.sensor import SensorEntity
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError

from .controller import ControlError
from .entity import JPaeanEntity
from .programs import MAX_DURATION_SECONDS, MIN_DURATION_SECONDS, PRESETS


async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities([ProgramSensor(entry.runtime_data)])


class ProgramSensor(JPaeanEntity, SensorEntity):
    _attr_icon = "mdi:chart-line"

    def __init__(self, runtime):
        super().__init__(runtime, "program", "Program")

    @property
    def available(self) -> bool:
        # Program status must remain visible even after a Bluetooth failure.
        return True

    @property
    def native_value(self):
        return self.runtime.controller.program_state

    @property
    def extra_state_attributes(self):
        controller = self.runtime.controller
        run = controller.program
        attrs = {
            "connected": controller.connected,
            "connection_state": controller.connection_state,
            "ready": controller.ready,
            "presets": PRESETS,
            "minimum_duration_seconds": MIN_DURATION_SECONDS,
            "maximum_duration_seconds": MAX_DURATION_SECONDS,
            "error": controller.program_error,
        }
        if run is not None:
            attrs.update(
                preset=run.preset,
                limits=list(run.limits),
                duration_seconds=run.duration_seconds,
                started_at=run.started_at,
                ends_at=run.started_at + run.duration_seconds if run.started_at else None,
            )
        return attrs

    async def async_start_program(
        self, preset, duration_seconds, internal_limit, external_limit, thrusting_limit
    ):
        try:
            await self.runtime.controller.start_program(
                preset, duration_seconds, (internal_limit, external_limit, thrusting_limit)
            )
        except ValueError as exc:
            raise ServiceValidationError(str(exc)) from exc
        except ControlError as exc:
            raise HomeAssistantError(str(exc)) from exc
