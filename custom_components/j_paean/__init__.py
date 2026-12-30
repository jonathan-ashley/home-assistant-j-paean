"""Local J-Paean Home Assistant integration."""
import asyncio
from dataclasses import dataclass
import logging
from time import monotonic
from pathlib import Path

from bleak_retry_connector import BleakClientWithServiceCache, establish_connection

from homeassistant.components import bluetooth
from homeassistant.components.frontend import add_extra_js_url, remove_extra_js_url
from homeassistant.components.http import StaticPathConfig
from homeassistant.config_entries import ConfigEntry, ConfigEntryState
from homeassistant.const import CONF_ADDRESS, EVENT_HOMEASSISTANT_STOP, Platform
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.typing import ConfigType
from homeassistant.helpers.storage import Store

from .const import DEVICE_NAME, DOMAIN, SERVICE_UUID, VERSION, WRITE_UUID
from .controller import Controller, ControlError
from .services import async_setup_services
from .library import ProgramLibrary

_LOGGER = logging.getLogger(__name__)
PLATFORMS = [Platform.NUMBER, Platform.BUTTON, Platform.SENSOR]
STATIC_URL = f"/{DOMAIN}"
SCRIPT_URL = f"{STATIC_URL}/j-paean-card.js?v={VERSION}"
CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    await hass.http.async_register_static_paths([
        StaticPathConfig(STATIC_URL, str(Path(__file__).parent / "www"), False)
    ])
    async_setup_services(hass)
    return True


@dataclass
class Runtime:
    controller: Controller
    signal: str
    address: str
    hass: HomeAssistant
    library: ProgramLibrary

    @property
    def available(self) -> bool:
        return self.controller.connected or bluetooth.async_address_present(
            self.hass, self.address, connectable=True
        )


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    address = entry.data[CONF_ADDRESS]
    signal = f"{DOMAIN}_{entry.entry_id}"

    @callback
    def changed() -> None:
        async_dispatcher_send(hass, signal)

    async def connect(disconnected):
        def fresh(info: bluetooth.BluetoothServiceInfoBleak) -> bool:
            return monotonic() - info.time <= 10

        try:
            info = bluetooth.async_last_service_info(hass, address, connectable=True)
            if info is None or not fresh(info):
                # Avoid spending a connection attempt on an old cached advertisement.
                try:
                    await bluetooth.async_process_advertisements(
                        hass, fresh, {"address": address, "connectable": True},
                        bluetooth.BluetoothScanningMode.ACTIVE, 6,
                    )
                except TimeoutError:
                    # Identical advertisements may refresh the cache without
                    # triggering the change callback.
                    info = bluetooth.async_last_service_info(hass, address, connectable=True)
                    if info is None or not fresh(info):
                        raise ControlError(
                            "No recent connectable J-Paean advertisement; check power and range"
                        ) from None
            device = bluetooth.async_ble_device_from_address(hass, address, connectable=True)
            if device is None:
                raise ControlError("Device is not visible to a connectable Bluetooth adapter")
            client = await establish_connection(
                BleakClientWithServiceCache, device, DEVICE_NAME,
                disconnected_callback=disconnected, max_attempts=2,
            )
        except Exception:
            try:
                reason = bluetooth.async_address_reachability_diagnostics(
                    hass, address, bluetooth.BluetoothReachabilityIntent.CONNECTION,
                )
                _LOGGER.warning("J-Paean connection reachability: %s", reason)
            except Exception:
                _LOGGER.debug("Could not collect Bluetooth reachability details", exc_info=True)
            raise
        try:
            service = client.services.get_service(SERVICE_UUID)
            characteristic = service.get_characteristic(WRITE_UUID) if service is not None else None
            if characteristic is None or "write-without-response" not in characteristic.properties:
                raise ControlError("Expected J-Paean GATT characteristic is missing")
        except BaseException:
            try:
                async with asyncio.timeout(8):
                    await client.disconnect()
            except Exception:
                _LOGGER.warning("Could not close unvalidated J-Paean connection", exc_info=True)
            raise
        return client

    controller = Controller(connect, changed)
    library = ProgramLibrary(Store(hass, 1, f"{DOMAIN}.{entry.entry_id}.programs"), changed)
    await library.load()
    entry.runtime_data = Runtime(controller, signal, address, hass, library)

    @callback
    def advertisement(_info, _change) -> None:
        changed()

    @callback
    def unavailable(_info) -> None:
        changed()

    async def shutdown(_event) -> None:
        try:
            await controller.close()
        except ControlError:
            _LOGGER.warning("Unable to verify J-Paean stop on shutdown; switch off physically", exc_info=True)

    entry.async_on_unload(bluetooth.async_register_callback(
        hass, advertisement, {"address": address, "connectable": True},
        bluetooth.BluetoothScanningMode.ACTIVE,
    ))
    entry.async_on_unload(bluetooth.async_track_unavailable(
        hass, unavailable, address, connectable=True,
    ))
    entry.async_on_unload(hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STOP, shutdown))
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    add_extra_js_url(hass, SCRIPT_URL)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    controller = entry.runtime_data.controller
    try:
        await controller.close()
    except ControlError:
        _LOGGER.warning("Unable to verify J-Paean stop on unload; switch off physically", exc_info=True)
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unloaded and not any(
        other.state is ConfigEntryState.LOADED
        for other in hass.config_entries.async_entries(DOMAIN)
        if other.entry_id != entry.entry_id
    ):
        try:
            remove_extra_js_url(hass, SCRIPT_URL)
        except KeyError:
            pass
    return unloaded


async def async_remove_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Remove device-scoped custom programs when the config entry is deleted."""
    await Store(hass, 1, f"{DOMAIN}.{entry.entry_id}.programs").async_remove()
