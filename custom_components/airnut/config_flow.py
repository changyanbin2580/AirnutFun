"""Config flow for the Airnut Fun integration."""

from __future__ import annotations

from datetime import datetime, time as dt_time, timedelta
import ipaddress
from typing import Any

import voluptuous as vol

from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.core import callback
from homeassistant.helpers import device_registry as dr, selector

from .const import (
    CONF_AMAP_KEY,
    CONF_DEVICES,
    CONF_IS_NIGHT_UPDATE,
    CONF_LEGACY_WEATHER_CODE,
    CONF_NIGHT_DND,
    CONF_NIGHT_END,
    CONF_NIGHT_START,
    CONF_SCAN_INTERVAL,
    CONF_WEATHER_CODE,
    CONF_WEATHER_INTERVAL,
    DEFAULT_NIGHT_DND,
    DEFAULT_NIGHT_END,
    DEFAULT_NIGHT_START,
    DEFAULT_SCAN_INTERVAL,
    DEFAULT_WEATHER_CODE,
    DEFAULT_WEATHER_INTERVAL,
    DOMAIN,
)
from .hub import async_validate_amap, parse_time_str, resolve_night_dnd

CONF_DEVICE_IP = "device_ip"
CONF_DEVICE_NAME = "device_name"
CONF_REMOVE_DEVICES = "remove_devices"


def _normalize_time_str(value: Any, default: str) -> str:
    """Normalize a time-like value to HH:MM:SS string."""
    parsed = parse_time_str(value, default)
    return parsed.strftime("%H:%M:%S")


def _build_settings_schema(defaults: dict[str, Any]) -> vol.Schema:
    """Build the settings form schema for user setup and options."""
    return vol.Schema(
        {
            vol.Required(
                CONF_SCAN_INTERVAL,
                default=int(defaults.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL)),
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=30,
                    max=86400,
                    step=10,
                    unit_of_measurement="s",
                    mode=selector.NumberSelectorMode.BOX,
                )
            ),
            vol.Required(
                CONF_NIGHT_DND,
                default=resolve_night_dnd(defaults),
            ): selector.BooleanSelector(),
            vol.Required(
                CONF_NIGHT_START,
                default=_normalize_time_str(
                    defaults.get(CONF_NIGHT_START), DEFAULT_NIGHT_START
                ),
            ): selector.TimeSelector(),
            vol.Required(
                CONF_NIGHT_END,
                default=_normalize_time_str(
                    defaults.get(CONF_NIGHT_END), DEFAULT_NIGHT_END
                ),
            ): selector.TimeSelector(),
            vol.Optional(
                CONF_AMAP_KEY,
                default=str(defaults.get(CONF_AMAP_KEY, "")),
            ): selector.TextSelector(),
            vol.Optional(
                CONF_WEATHER_CODE,
                default=str(defaults.get(CONF_WEATHER_CODE, DEFAULT_WEATHER_CODE)),
            ): selector.TextSelector(),
            vol.Required(
                CONF_WEATHER_INTERVAL,
                default=int(
                    defaults.get(CONF_WEATHER_INTERVAL, DEFAULT_WEATHER_INTERVAL)
                ),
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=60,
                    max=86400,
                    step=60,
                    unit_of_measurement="s",
                    mode=selector.NumberSelectorMode.BOX,
                )
            ),
        }
    )


def _normalize_settings_input(user_input: dict[str, Any]) -> dict[str, Any]:
    """Normalize form output types for storage in ConfigEntry."""
    return {
        CONF_SCAN_INTERVAL: int(user_input[CONF_SCAN_INTERVAL]),
        CONF_NIGHT_DND: bool(user_input.get(CONF_NIGHT_DND, DEFAULT_NIGHT_DND)),
        CONF_NIGHT_START: _normalize_time_str(
            user_input[CONF_NIGHT_START], DEFAULT_NIGHT_START
        ),
        CONF_NIGHT_END: _normalize_time_str(
            user_input[CONF_NIGHT_END], DEFAULT_NIGHT_END
        ),
        CONF_AMAP_KEY: str(user_input.get(CONF_AMAP_KEY, "")).strip(),
        CONF_WEATHER_CODE: (
            str(user_input.get(CONF_WEATHER_CODE, DEFAULT_WEATHER_CODE)).strip()
            or DEFAULT_WEATHER_CODE
        ),
        CONF_WEATHER_INTERVAL: max(
            60, int(user_input.get(CONF_WEATHER_INTERVAL, DEFAULT_WEATHER_INTERVAL))
        ),
    }


class AirnutConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle a config flow for Airnut Fun."""

    VERSION = 1

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> AirnutOptionsFlow:
        """Return the options flow handler."""
        return AirnutOptionsFlow()

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Handle the initial UI configuration step."""
        await self.async_set_unique_id(DOMAIN)
        self._abort_if_unique_id_configured()

        errors: dict[str, str] = {}
        if user_input is not None:
            normalized = _normalize_settings_input(user_input)
            amap_key = normalized[CONF_AMAP_KEY]
            if amap_key:
                err = await async_validate_amap(
                    self.hass, amap_key, normalized[CONF_WEATHER_CODE]
                )
                if err:
                    errors["base"] = err

            if not errors:
                normalized[CONF_DEVICES] = {}
                return self.async_create_entry(title="空气果", data=normalized)

        defaults = user_input or {}
        return self.async_show_form(
            step_id="user",
            data_schema=_build_settings_schema(defaults),
            errors=errors,
        )

    async def async_step_import(
        self, import_config: dict[str, Any]
    ) -> ConfigFlowResult:
        """Import legacy configuration.yaml settings into a ConfigEntry."""
        await self.async_set_unique_id(DOMAIN)
        self._abort_if_unique_id_configured()

        scan_raw = import_config.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL)
        if isinstance(scan_raw, timedelta):
            scan_interval = max(30, int(scan_raw.total_seconds()))
        else:
            scan_interval = max(30, int(scan_raw))

        night_start_raw = import_config.get(CONF_NIGHT_START, DEFAULT_NIGHT_START)
        if isinstance(night_start_raw, (datetime, dt_time)):
            night_start = night_start_raw.strftime("%H:%M:%S")
        else:
            night_start = _normalize_time_str(night_start_raw, DEFAULT_NIGHT_START)

        night_end_raw = import_config.get(CONF_NIGHT_END, DEFAULT_NIGHT_END)
        if isinstance(night_end_raw, (datetime, dt_time)):
            night_end = night_end_raw.strftime("%H:%M:%S")
        else:
            night_end = _normalize_time_str(night_end_raw, DEFAULT_NIGHT_END)

        weather_code = str(
            import_config.get(
                CONF_WEATHER_CODE,
                import_config.get(CONF_LEGACY_WEATHER_CODE, DEFAULT_WEATHER_CODE),
            )
        ).strip() or DEFAULT_WEATHER_CODE

        data = {
            CONF_SCAN_INTERVAL: scan_interval,
            CONF_NIGHT_DND: resolve_night_dnd(import_config),
            CONF_NIGHT_START: night_start,
            CONF_NIGHT_END: night_end,
            CONF_AMAP_KEY: str(import_config.get(CONF_AMAP_KEY, "")).strip(),
            CONF_WEATHER_CODE: weather_code,
            CONF_WEATHER_INTERVAL: DEFAULT_WEATHER_INTERVAL,
            CONF_DEVICES: {},
        }
        return self.async_create_entry(title="空气果", data=data)


class AirnutOptionsFlow(OptionsFlow):
    """Handle options flow for Airnut Fun."""

    def _merged_options(self) -> dict[str, Any]:
        """Return merged data and options for the config entry."""
        return {**self.config_entry.data, **self.config_entry.options}

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Show the main options menu."""
        return self.async_show_menu(
            step_id="init",
            menu_options=["settings", "add_device", "remove_device"],
        )

    async def async_step_settings(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Edit global server and weather settings."""
        merged = self._merged_options()
        errors: dict[str, str] = {}

        if user_input is not None:
            normalized = _normalize_settings_input(user_input)
            amap_key = normalized[CONF_AMAP_KEY]
            if amap_key:
                err = await async_validate_amap(
                    self.hass, amap_key, normalized[CONF_WEATHER_CODE]
                )
                if err:
                    errors["base"] = err

            if not errors:
                new_options = {**self.config_entry.options, **normalized}
                new_options.pop(CONF_IS_NIGHT_UPDATE, None)
                if CONF_DEVICES not in new_options:
                    new_options[CONF_DEVICES] = dict(merged.get(CONF_DEVICES) or {})
                return self.async_create_entry(title="", data=new_options)

        defaults = user_input or merged
        return self.async_show_form(
            step_id="settings",
            data_schema=_build_settings_schema(defaults),
            errors=errors,
        )

    async def async_step_add_device(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Add or rename a known Airnut device by IP."""
        merged = self._merged_options()
        errors: dict[str, str] = {}

        if user_input is not None:
            ip_str = str(user_input[CONF_DEVICE_IP]).strip()
            name_str = str(user_input[CONF_DEVICE_NAME]).strip()
            try:
                ipaddress.ip_address(ip_str)
            except ValueError:
                errors[CONF_DEVICE_IP] = "invalid_ip"

            if not errors:
                devices = dict(merged.get(CONF_DEVICES) or {})
                devices[ip_str] = name_str or f"空气果 ({ip_str})"
                new_options = {**self.config_entry.options, CONF_DEVICES: devices}
                return self.async_create_entry(title="", data=new_options)

        schema = vol.Schema(
            {
                vol.Required(
                    CONF_DEVICE_IP,
                    default=(user_input or {}).get(CONF_DEVICE_IP, ""),
                ): selector.TextSelector(),
                vol.Required(
                    CONF_DEVICE_NAME,
                    default=(user_input or {}).get(CONF_DEVICE_NAME, ""),
                ): selector.TextSelector(),
            }
        )
        return self.async_show_form(
            step_id="add_device",
            data_schema=schema,
            errors=errors,
        )

    async def async_step_remove_device(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Remove configured Airnut devices."""
        merged = self._merged_options()
        devices = dict(merged.get(CONF_DEVICES) or {})

        if not devices:
            return self.async_abort(reason="no_devices")

        if user_input is not None:
            to_remove = set(user_input.get(CONF_REMOVE_DEVICES) or [])
            if to_remove:
                dev_reg = dr.async_get(self.hass)
                if dev_reg is not None:
                    for ip in to_remove:
                        device = dev_reg.async_get_device(identifiers={(DOMAIN, ip)})
                        if device is not None:
                            dev_reg.async_remove_device(device.id)
            remaining = {ip: name for ip, name in devices.items() if ip not in to_remove}
            new_options = {**self.config_entry.options, CONF_DEVICES: remaining}
            return self.async_create_entry(title="", data=new_options)

        options = [
            selector.SelectOptionDict(value=ip, label=f"{name} ({ip})")
            for ip, name in devices.items()
        ]
        schema = vol.Schema(
            {
                vol.Required(CONF_REMOVE_DEVICES): selector.SelectSelector(
                    selector.SelectSelectorConfig(
                        options=options,
                        multiple=True,
                        mode=selector.SelectSelectorMode.LIST,
                    )
                )
            }
        )
        return self.async_show_form(step_id="remove_device", data_schema=schema)
