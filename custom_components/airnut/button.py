"""Button platform for the Airnut Fun integration."""

from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import AirnutConfigEntry
from .const import DOMAIN, SIGNAL_DEVICE_NEW
from .hub import AirnutHub


async def async_setup_entry(
    hass: HomeAssistant,
    entry: AirnutConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Airnut detect button entities from a config entry."""
    hub = entry.runtime_data
    registered_ips: set[str] = set()

    @callback
    def _async_add_device_button(ip: str) -> None:
        if ip in registered_ips:
            return
        registered_ips.add(ip)
        async_add_entities([AirnutDetectButton(hub, ip)])

    for ip in sorted(hub.known_ips):
        _async_add_device_button(ip)

    entry.async_on_unload(
        async_dispatcher_connect(
            hass,
            f"{SIGNAL_DEVICE_NEW}_{entry.entry_id}",
            _async_add_device_button,
        )
    )


class AirnutDetectButton(ButtonEntity):
    """Button to trigger an immediate Airnut PM2.5 detection cycle."""

    _attr_has_entity_name = True
    _attr_translation_key = "detect"
    _attr_icon = "mdi:radar"

    def __init__(self, hub: AirnutHub, ip: str) -> None:
        """Initialize the detect button."""
        self._hub = hub
        self._ip = ip
        self._attr_unique_id = f"{ip.replace('.', '_')}_detect"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, ip)},
            name=hub.get_device_name(ip),
            manufacturer="Airnut",
            model="Airnut Fun",
        )

    async def async_press(self) -> None:
        """Trigger a manual detection request on the device."""
        await self._hub.async_send_detect(ip=self._ip, fromhost="manual")
