"""The Airnut Fun integration."""

from __future__ import annotations

import datetime
import logging

import voluptuous as vol

from homeassistant.config_entries import SOURCE_IMPORT, ConfigEntry
from homeassistant.const import CONF_SCAN_INTERVAL
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryNotReady
from homeassistant.helpers import device_registry as dr
import homeassistant.helpers.config_validation as cv
from homeassistant.helpers.typing import ConfigType

from .const import (
    CONF_AMAP_KEY,
    CONF_DEVICES,
    CONF_IS_NIGHT_UPDATE,
    CONF_LEGACY_WEATHER_CODE,
    CONF_NIGHT_END,
    CONF_NIGHT_START,
    CONF_WEATHER_CODE,
    DEFAULT_IS_NIGHT_UPDATE,
    DEFAULT_SCAN_INTERVAL,
    DEFAULT_WEATHER_CODE,
    DOMAIN,
    PLATFORMS,
)
from .hub import AirnutHub

_LOGGER = logging.getLogger(__name__)

type AirnutConfigEntry = ConfigEntry[AirnutHub]

ZERO_TIME = datetime.datetime.fromtimestamp(0)

CONFIG_SCHEMA = vol.Schema(
    {
        DOMAIN: vol.Schema(
            {
                vol.Optional(CONF_NIGHT_START, default=ZERO_TIME): cv.datetime,
                vol.Optional(CONF_NIGHT_END, default=ZERO_TIME): cv.datetime,
                vol.Optional(
                    CONF_IS_NIGHT_UPDATE, default=DEFAULT_IS_NIGHT_UPDATE
                ): cv.boolean,
                vol.Optional(
                    CONF_SCAN_INTERVAL,
                    default=datetime.timedelta(seconds=DEFAULT_SCAN_INTERVAL),
                ): cv.time_period,
                vol.Optional(
                    CONF_WEATHER_CODE, default=DEFAULT_WEATHER_CODE
                ): cv.string,
                vol.Optional(
                    CONF_LEGACY_WEATHER_CODE, default=DEFAULT_WEATHER_CODE
                ): cv.string,
                vol.Optional(CONF_AMAP_KEY, default=""): cv.string,
            },
            extra=vol.ALLOW_EXTRA,
        )
    },
    extra=vol.ALLOW_EXTRA,
)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Set up Airnut from legacy configuration.yaml via import flow."""
    if DOMAIN in config:
        _LOGGER.warning(
            "YAML configuration for '%s' is deprecated and has been imported into the UI; "
            "please remove 'airnut:' from configuration.yaml",
            DOMAIN,
        )
        hass.async_create_task(
            hass.config_entries.flow.async_init(
                DOMAIN,
                context={"source": SOURCE_IMPORT},
                data=dict(config[DOMAIN]),
            )
        )
    return True


async def async_setup_entry(hass: HomeAssistant, entry: AirnutConfigEntry) -> bool:
    """Set up Airnut Fun from a config entry."""
    hub = AirnutHub(hass, entry)
    try:
        await hub.async_start()
    except OSError as err:
        raise ConfigEntryNotReady(
            f"Failed to bind Airnut TCP server on port {hub.port}: {err}"
        ) from err

    entry.runtime_data = hub
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(entry.add_update_listener(async_reload_entry))
    return True


async def async_unload_entry(hass: HomeAssistant, entry: AirnutConfigEntry) -> bool:
    """Unload an Airnut Fun config entry."""
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unload_ok:
        await entry.runtime_data.async_stop()
    return unload_ok


async def async_reload_entry(hass: HomeAssistant, entry: AirnutConfigEntry) -> None:
    """Reload the integration when options are updated."""
    await hass.config_entries.async_reload(entry.entry_id)


async def async_remove_config_entry_device(
    hass: HomeAssistant,
    config_entry: AirnutConfigEntry,
    device_entry: dr.DeviceEntry,
) -> bool:
    """Allow removing an offline Airnut device from the HA UI."""
    hub = config_entry.runtime_data
    ips = [
        identifier
        for domain, identifier in device_entry.identifiers
        if domain == DOMAIN
    ]
    if any(hub.is_connected(ip) for ip in ips):
        return False

    devices = dict(config_entry.options.get(CONF_DEVICES) or {})
    changed = False
    for ip in ips:
        hub.remove_device(ip)
        if ip in devices:
            devices.pop(ip, None)
            changed = True

    if changed:
        new_options = {**config_entry.options, CONF_DEVICES: devices}
        hass.config_entries.async_update_entry(config_entry, options=new_options)

    return True
