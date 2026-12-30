"""Program status and the shared preset definitions for the dashboard."""
from homeassistant.components.sensor import SensorEntity
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError

from .controller import ControlError
from .entity import JPaeanEntity
from .programs import MAX_DURATION_SECONDS, MIN_DURATION_SECONDS, PRESETS
from .library import MAX_CYCLE_SECONDS, MAX_FRAMES, MAX_PROGRAMS


async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities([ProgramSensor(entry.runtime_data)])


class ProgramSensor(JPaeanEntity, SensorEntity):
    _attr_icon = "mdi:chart-line"
    _unrecorded_attributes = frozenset({"presets", "custom_programs", "custom_program_limits", "running_pattern"})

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
            "custom_programs": self.runtime.library.items,
            "custom_program_limits": {"max_programs": MAX_PROGRAMS, "max_frames": MAX_FRAMES, "max_cycle_seconds": MAX_CYCLE_SECONDS},
            "idle_disconnect_at": controller.idle_disconnect_at,
            "minimum_duration_seconds": MIN_DURATION_SECONDS,
            "maximum_duration_seconds": MAX_DURATION_SECONDS,
            "error": controller.program_error,
        }
        if run is not None:
            attrs.update(
                preset=run.preset,
                running_pattern=run.pattern,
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
                preset, duration_seconds, (internal_limit, external_limit, thrusting_limit),
                custom_patterns=self.runtime.library.items,
            )
        except ValueError as exc:
            raise ServiceValidationError(str(exc)) from exc
        except ControlError as exc:
            raise HomeAssistantError(str(exc)) from exc


    async def async_save_program(self, definition, program_id=None, expected_revision=None):
        try:
            await self.runtime.library.save(definition, program_id, expected_revision)
        except ValueError as exc:
            raise ServiceValidationError(str(exc)) from exc
        except OSError as exc:
            raise HomeAssistantError("Unable to save custom programs") from exc

    async def async_delete_program(self, program_id, expected_revision):
        try:
            await self.runtime.library.delete(program_id, expected_revision)
        except ValueError as exc:
            raise ServiceValidationError(str(exc)) from exc
        except OSError as exc:
            raise HomeAssistantError("Unable to save custom programs") from exc
