"""Register actions using Home Assistant's permission-checked entity targeting."""
import probatio

from homeassistant.components.sensor import DOMAIN as SENSOR_DOMAIN
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import service

from .const import DOMAIN
from .programs import MAX_DURATION_SECONDS, MIN_DURATION_SECONDS


def _integer(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise probatio.Invalid("Expected an integer")
    try:
        if int(value) != value:
            raise probatio.Invalid("Expected an integer")
        return int(value)
    except (ValueError, OverflowError) as exc:
        raise probatio.Invalid("Expected an integer") from exc


@callback
def async_setup_services(hass: HomeAssistant) -> None:
    level = probatio.All(_integer, probatio.Range(min=0, max=100))
    service.async_register_platform_entity_service(
        hass,
        DOMAIN,
        "start_program",
        entity_domain=SENSOR_DOMAIN,
        schema={
            probatio.Required("preset"): str,
            probatio.Required("duration_seconds"): probatio.All(
                _integer, probatio.Range(min=MIN_DURATION_SECONDS, max=MAX_DURATION_SECONDS)
            ),
            probatio.Required("internal_limit"): level,
            probatio.Required("external_limit"): level,
            probatio.Required("thrusting_limit"): level,
        },
        func="async_start_program",
    )
    service.async_register_platform_entity_service(
        hass, DOMAIN, "save_program", entity_domain=SENSOR_DOMAIN,
        schema={
            probatio.Required("definition"): dict,
            probatio.Optional("program_id"): str,
            probatio.Optional("expected_revision"): _integer,
        }, func="async_save_program",
    )
    service.async_register_platform_entity_service(
        hass, DOMAIN, "delete_program", entity_domain=SENSOR_DOMAIN,
        schema={
            probatio.Required("program_id"): str,
            probatio.Required("expected_revision"): _integer,
        }, func="async_delete_program",
    )
