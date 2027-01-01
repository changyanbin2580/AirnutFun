"""Sensor platform for the Airnut Fun integration."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
import logging
from typing import Any

import voluptuous as vol

from homeassistant.components.sensor import (
    PLATFORM_SCHEMA as BASE_PLATFORM_SCHEMA,
    RestoreSensor,
    SensorDeviceClass,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import (
    CONCENTRATION_MICROGRAMS_PER_CUBIC_METER,
    CONF_NAME,
    PERCENTAGE,
    UnitOfTemperature,
)
from homeassistant.core import HomeAssistant, callback
import homeassistant.helpers.config_validation as cv
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.typing import ConfigType, DiscoveryInfoType, StateType

from . import AirnutConfigEntry
from .const import (
    ATTR_BATTERY,
    ATTR_HUMIDITY,
    ATTR_PM25,
    ATTR_TEMPERATURE,
    ATTR_WEATHER,
    DOMAIN,
    SIGNAL_DATA_UPDATED,
    SIGNAL_DEVICE_NEW,
)
from .hub import AirnutDeviceData, AirnutHub

_LOGGER = logging.getLogger(__name__)

# Retained solely so legacy YAML sensor entries do not break startup before removal.
PLATFORM_SCHEMA = BASE_PLATFORM_SCHEMA.extend(
    {
        vol.Optional(CONF_NAME, default="Airnut Fun"): cv.string,
        vol.Required("ip"): cv.string,
        vol.Required("type"): vol.Any(
            ATTR_TEMPERATURE,
            ATTR_HUMIDITY,
            ATTR_PM25,
            ATTR_BATTERY,
            "weathe",
            ATTR_WEATHER,
        ),
    }
)


async def async_setup_platform(
    hass: HomeAssistant,
    config: ConfigType,
    async_add_entities: AddEntitiesCallback,
    discovery_info: DiscoveryInfoType | None = None,
) -> None:
    """Warn on deprecated YAML sensor platform configuration."""
    _LOGGER.warning(
        "YAML 'sensor: - platform: airnut' configuration is deprecated and ignored; "
        "devices are now auto-discovered via the Airnut Fun UI integration"
    )


@dataclass(frozen=True, kw_only=True)
class AirnutSensorEntityDescription(SensorEntityDescription):
    """Describe an Airnut sensor entity."""

    value_fn: Callable[[AirnutDeviceData], StateType]


SENSOR_DESCRIPTIONS: tuple[AirnutSensorEntityDescription, ...] = (
    AirnutSensorEntityDescription(
        key=ATTR_TEMPERATURE,
        translation_key="temperature",
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        suggested_display_precision=1,
        value_fn=lambda data: data.temperature,
    ),
    AirnutSensorEntityDescription(
        key=ATTR_HUMIDITY,
        translation_key="humidity",
        device_class=SensorDeviceClass.HUMIDITY,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=PERCENTAGE,
        suggested_display_precision=1,
        value_fn=lambda data: data.humidity,
    ),
    AirnutSensorEntityDescription(
        key=ATTR_PM25,
        translation_key="pm25",
        device_class=SensorDeviceClass.PM25,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=CONCENTRATION_MICROGRAMS_PER_CUBIC_METER,
        value_fn=lambda data: data.pm25,
    ),
    AirnutSensorEntityDescription(
        key=ATTR_BATTERY,
        translation_key="battery",
        device_class=SensorDeviceClass.BATTERY,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=PERCENTAGE,
        value_fn=lambda data: data.battery,
    ),
    AirnutSensorEntityDescription(
        key=ATTR_WEATHER,
        translation_key="weather",
        icon="mdi:weather-partly-cloudy",
        value_fn=lambda data: data.weather,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: AirnutConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Airnut sensor entities from a config entry."""
    hub = entry.runtime_data
    registered_ips: set[str] = set()

    @callback
    def _async_add_device_sensors(ip: str) -> None:
        if ip in registered_ips:
            return
        registered_ips.add(ip)
        async_add_entities(
            AirnutSensor(hub, entry, ip, description)
            for description in SENSOR_DESCRIPTIONS
        )

    for ip in sorted(hub.known_ips):
        _async_add_device_sensors(ip)

    entry.async_on_unload(
        async_dispatcher_connect(
            hass,
            f"{SIGNAL_DEVICE_NEW}_{entry.entry_id}",
            _async_add_device_sensors,
        )
    )


class AirnutSensor(RestoreSensor):
    """Representation of an Airnut Fun sensor."""

    entity_description: AirnutSensorEntityDescription
    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(
        self,
        hub: AirnutHub,
        entry: AirnutConfigEntry,
        ip: str,
        description: AirnutSensorEntityDescription,
    ) -> None:
        """Initialize the Airnut sensor."""
        self._hub = hub
        self._entry = entry
        self._ip = ip
        self.entity_description = description
        self._attr_unique_id = f"{ip.replace('.', '_')}_{description.key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, ip)},
            name=hub.get_device_name(ip),
            manufacturer="Airnut",
            model="Airnut Fun",
        )

    @property
    def available(self) -> bool:
        """Return True while the Airnut device is connected."""
        device_data = self._hub.data.get(self._ip)
        return bool(device_data and device_data.connected)

    @property
    def native_value(self) -> StateType:
        """Return the current sensor value."""
        device_data = self._hub.data.get(self._ip)
        if device_data is None:
            return None
        return self.entity_description.value_fn(device_data)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return connection metadata and last update timestamp."""
        device_data = self._hub.data.get(self._ip)
        if device_data is None:
            return {"ip": self._ip, "connected": False, "last_update": None}
        return {
            "ip": self._ip,
            "connected": device_data.connected,
            "last_update": device_data.last_update,
        }

    async def async_added_to_hass(self) -> None:
        """Restore last value if available and subscribe to push updates."""
        await super().async_added_to_hass()
        last_sensor_data = await self.async_get_last_sensor_data()
        if (
            last_sensor_data is not None
            and last_sensor_data.native_value is not None
        ):
            device_data = self._hub.data.get(self._ip)
            if device_data is not None:
                key = self.entity_description.key
                val = last_sensor_data.native_value
                try:
                    if key == ATTR_TEMPERATURE and device_data.temperature is None:
                        device_data.temperature = round(float(val), 1)
                    elif key == ATTR_HUMIDITY and device_data.humidity is None:
                        device_data.humidity = round(float(val), 1)
                    elif key == ATTR_PM25 and device_data.pm25 is None:
                        device_data.pm25 = int(float(val))
                    elif key == ATTR_BATTERY and device_data.battery is None:
                        device_data.battery = int(float(val))
                except (TypeError, ValueError):
                    pass

        self.async_on_remove(
            async_dispatcher_connect(
                self.hass,
                f"{SIGNAL_DATA_UPDATED}_{self._entry.entry_id}_{self._ip}",
                self.async_write_ha_state,
            )
        )
