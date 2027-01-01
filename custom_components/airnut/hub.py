"""Async TCP hub and weather client for the Airnut Fun integration."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, time as dt_time, timedelta
import json
import logging
import re
import socket
import sys
import time
from typing import Any

import aiohttp

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.util import dt as dt_util

from .const import (
    CONF_AMAP_KEY,
    CONF_DEVICES,
    CONF_IS_NIGHT_UPDATE,
    CONF_NIGHT_DND,
    CONF_NIGHT_END,
    CONF_NIGHT_START,
    CONF_SCAN_INTERVAL,
    CONF_WEATHER_CODE,
    CONF_WEATHER_INTERVAL,
    DEFAULT_HOST,
    DEFAULT_NIGHT_DND,
    DEFAULT_NIGHT_END,
    DEFAULT_NIGHT_START,
    DEFAULT_PORT,
    DEFAULT_SCAN_INTERVAL,
    DEFAULT_WEATHER_CODE,
    DEFAULT_WEATHER_INTERVAL,
    DOMAIN,
    OFFLINE_GRACE_SECONDS,
    SIGNAL_DATA_UPDATED,
    SIGNAL_DEVICE_NEW,
    WEATHER_MAPPING,
)

_LOGGER = logging.getLogger(__name__)

MAX_BUFFER_BYTES = 65536
LINE_SPLIT_RE = re.compile(r"\n\r|\r\n|\n")
AMAP_WEATHER_URL = "https://restapi.amap.com/v3/weather/weatherInfo"
AMAP_HEADERS = {
    "user-agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
    )
}


@dataclass
class AirnutDeviceData:
    """Latest telemetry and connection state for a single Airnut device."""

    temperature: float | None = None
    humidity: float | None = None
    pm25: int | None = None
    battery: int | None = None
    weather: str | None = None
    last_update: str | None = None
    connected: bool = False


def parse_time_str(value: str | dt_time | datetime | None, default: str = "00:00:00") -> dt_time:
    """Safely parse a time string, time, or datetime into datetime.time."""
    if isinstance(value, datetime):
        return value.time().replace(microsecond=0)
    if isinstance(value, dt_time):
        return value.replace(microsecond=0)
    if isinstance(value, str):
        text = value.strip()
        for fmt in ("%H:%M:%S", "%H:%M"):
            try:
                return datetime.strptime(text, fmt).time()
            except ValueError:
                continue
    return datetime.strptime(default, "%H:%M:%S").time()


def is_in_night_window(now_time: dt_time, start_time: dt_time, end_time: dt_time) -> bool:
    """Return True if now_time falls inside the [start_time, end_time) night window."""
    if start_time == end_time:
        return False
    if start_time < end_time:
        return start_time <= now_time < end_time
    return now_time >= start_time or now_time < end_time


def resolve_night_dnd(mapping: dict[str, Any]) -> bool:
    """Resolve night DND state from either night_dnd or legacy is_night_update."""
    if CONF_NIGHT_DND in mapping:
        return bool(mapping[CONF_NIGHT_DND])
    if CONF_IS_NIGHT_UPDATE in mapping:
        return not bool(mapping[CONF_IS_NIGHT_UPDATE])
    return DEFAULT_NIGHT_DND


def get_device_timestamp() -> int:
    """Return local-offset Unix timestamp expected by Airnut firmware."""
    now_local = dt_util.now()
    offset = now_local.utcoffset()
    offset_seconds = int(offset.total_seconds()) if offset is not None else 8 * 3600
    return int(time.time()) + offset_seconds


async def async_validate_amap(
    hass: HomeAssistant, amap_key: str, weather_code: str
) -> str | None:
    """Validate an Amap key and city code.

    Returns None when valid, or an error key string on failure.
    """
    session = async_get_clientsession(hass)
    params = {
        "city": weather_code or DEFAULT_WEATHER_CODE,
        "key": amap_key,
        "extensions": "base",
    }
    try:
        async with session.get(
            AMAP_WEATHER_URL,
            params=params,
            headers=AMAP_HEADERS,
            timeout=aiohttp.ClientTimeout(total=10),
        ) as resp:
            if resp.status != 200:
                return "cannot_connect"
            payload = await resp.json(content_type=None)
    except (aiohttp.ClientError, TimeoutError, ValueError) as err:
        _LOGGER.debug("Amap validation request failed: %s", err)
        return "cannot_connect"

    if payload.get("status") == "1" and payload.get("lives"):
        return None
    _LOGGER.debug("Amap validation rejected response: %s", payload)
    return "invalid_amap_key"


class AirnutHub:
    """Manage the local TCP server, weather sync, and device data."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        """Initialize the Airnut hub from a config entry."""
        self.hass = hass
        self.entry = entry

        merged: dict[str, Any] = {**entry.data, **entry.options}
        self.port: int = DEFAULT_PORT
        self.scan_interval: int = max(30, int(merged.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL)))
        self.night_dnd: bool = resolve_night_dnd(merged)
        self.night_start: dt_time = parse_time_str(
            merged.get(CONF_NIGHT_START), DEFAULT_NIGHT_START
        )
        self.night_end: dt_time = parse_time_str(
            merged.get(CONF_NIGHT_END), DEFAULT_NIGHT_END
        )
        self.weather_code: str = str(
            merged.get(CONF_WEATHER_CODE, DEFAULT_WEATHER_CODE)
        ).strip() or DEFAULT_WEATHER_CODE
        self.weather_interval: int = max(
            60, int(merged.get(CONF_WEATHER_INTERVAL, DEFAULT_WEATHER_INTERVAL))
        )
        self.amap_key: str = str(merged.get(CONF_AMAP_KEY, "")).strip()
        raw_devices = merged.get(CONF_DEVICES) or {}
        self.devices: dict[str, str] = {
            str(ip): str(name) for ip, name in raw_devices.items()
        }

        self._weather_state: int = 1
        self._weather_status: str = "未知"
        self.data: dict[str, AirnutDeviceData] = {
            ip: AirnutDeviceData(weather=self._weather_status) for ip in self.devices
        }

        self._server: asyncio.AbstractServer | None = None
        self._clients: dict[str, asyncio.StreamWriter] = {}
        self._unsubs: list[Callable[[], None]] = []
        self._bg_tasks: set[asyncio.Task[Any]] = set()
        self._offline_tasks: dict[str, asyncio.Task[Any]] = {}
        self.offline_grace_seconds: float = OFFLINE_GRACE_SECONDS

    @property
    def known_ips(self) -> set[str]:
        """Return all known device IPs (configured or discovered)."""
        return set(self.devices.keys()) | set(self.data.keys())

    def is_connected(self, ip: str) -> bool:
        """Return True if the device IP currently has an active TCP connection."""
        return ip in self._clients

    def remove_device(self, ip: str) -> None:
        """Remove a device and cancel any pending offline transition task."""
        pending = self._offline_tasks.pop(ip, None)
        if pending is not None:
            pending.cancel()
        self.devices.pop(ip, None)
        self.data.pop(ip, None)

    def _restore_registered_devices(self) -> None:
        """Restore previously discovered devices from HA's Device Registry."""
        dev_reg = dr.async_get(self.hass)
        if dev_reg is None:
            return
        for device_entry in dr.async_entries_for_config_entry(
            dev_reg, self.entry.entry_id
        ):
            for domain, identifier in device_entry.identifiers:
                if domain == DOMAIN:
                    self.data.setdefault(
                        identifier, AirnutDeviceData(connected=False)
                    )

    @staticmethod
    def _enable_keepalive(sock: socket.socket | None) -> None:
        """Enable TCP keepalive to detect abrupt device power-off."""
        if sock is None:
            return
        try:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
            if hasattr(socket, "TCP_KEEPIDLE"):
                sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_KEEPIDLE, 60)
            if hasattr(socket, "TCP_KEEPINTVL"):
                sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_KEEPINTVL, 15)
            if hasattr(socket, "TCP_KEEPCNT"):
                sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_KEEPCNT, 4)
        except OSError as err:
            _LOGGER.debug("Failed to enable TCP keepalive: %s", err)

    def get_device_name(self, ip: str) -> str:
        """Return the friendly device name for an IP."""
        name = self.devices.get(ip, "").strip()
        return name if name else f"空气果 ({ip})"

    def _create_bg_task(self, coro: Any) -> asyncio.Task[Any]:
        """Create and track a background task so it is cancelled cleanly on stop."""
        task = self.hass.async_create_task(coro)
        self._bg_tasks.add(task)
        task.add_done_callback(self._bg_tasks.discard)
        return task

    async def async_start(self) -> None:
        """Restore known devices and start TCP server, weather refresh, and detect timer."""
        self._restore_registered_devices()

        server_kwargs: dict[str, Any] = {}
        if sys.platform != "win32":
            server_kwargs["reuse_address"] = True

        self._server = await asyncio.start_server(
            self._handle_client,
            DEFAULT_HOST,
            self.port,
            **server_kwargs,
        )
        _LOGGER.info("Airnut TCP server listening on %s:%s", DEFAULT_HOST, self.port)

        if self.amap_key:
            self._create_bg_task(self._async_fetch_weather())
            self._unsubs.append(
                async_track_time_interval(
                    self.hass,
                    self._async_fetch_weather,
                    timedelta(seconds=self.weather_interval),
                )
            )
        else:
            _LOGGER.info("Amap API key not configured; weather updates disabled")

        self._unsubs.append(
            async_track_time_interval(
                self.hass,
                self._async_periodic_detect,
                timedelta(seconds=self.scan_interval),
            )
        )

    async def async_stop(self) -> None:
        """Stop timers, background tasks, client connections, and the TCP server."""
        while self._unsubs:
            unsub = self._unsubs.pop()
            unsub()

        tasks = list(self._bg_tasks) + list(self._offline_tasks.values())
        self._offline_tasks.clear()
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)

        writers = list(self._clients.values())
        self._clients.clear()
        for writer in writers:
            await self._async_close_writer(writer)

        if self._server is not None:
            self._server.close()
            try:
                await self._server.wait_closed()
            except OSError as err:
                _LOGGER.debug("Error waiting for server close: %s", err)
            self._server = None

        _LOGGER.info("Airnut TCP server stopped")

    @staticmethod
    async def _async_close_writer(writer: asyncio.StreamWriter) -> None:
        """Close a StreamWriter safely."""
        if not writer.is_closing():
            writer.close()
        try:
            await writer.wait_closed()
        except (OSError, ConnectionError, asyncio.CancelledError):
            pass

    def _build_weather_msg(self) -> bytes:
        """Build the Airnut get_weather / time sync JSON payload."""
        payload = {
            "common": {"code": 0, "protocol": "get_weather"},
            "param": {
                "weather": str(self._weather_state),
                "time": get_device_timestamp(),
            },
        }
        return json.dumps(payload).encode("utf-8")

    @staticmethod
    def _build_detect_msg(fromhost: str) -> bytes:
        """Build the Airnut detect trigger JSON payload."""
        payload = {
            "common": {"device": "Fun_pm25", "protocol": "detect"},
            "param": {"fromport": 8023, "airid": 1010695, "fromhost": fromhost},
        }
        return json.dumps(payload).encode("utf-8")

    async def _async_write_to_client(self, ip: str, writer: asyncio.StreamWriter, data: bytes) -> bool:
        """Write bytes to a client StreamWriter and flush."""
        if writer.is_closing():
            return False
        try:
            writer.write(data)
            await writer.drain()
            return True
        except (OSError, ConnectionError) as err:
            _LOGGER.debug("Failed sending to Airnut %s: %s", ip, err)
            if not writer.is_closing():
                writer.close()
            return False

    async def _async_initial_detect(self, ip: str, writer: asyncio.StreamWriter) -> None:
        """Send an initial detect command 15 seconds after device connection."""
        try:
            await asyncio.sleep(15)
        except asyncio.CancelledError:
            return
        if self._clients.get(ip) is writer and not writer.is_closing():
            await self._async_write_to_client(ip, writer, self._build_detect_msg("one"))

    def _dispatch_device_new(self, ip: str) -> None:
        """Notify platforms that a new device IP appeared."""
        async_dispatcher_send(
            self.hass, f"{SIGNAL_DEVICE_NEW}_{self.entry.entry_id}", ip
        )

    def _dispatch_data_updated(self, ip: str) -> None:
        """Notify entities for a specific IP that data or connection state changed."""
        async_dispatcher_send(
            self.hass, f"{SIGNAL_DATA_UPDATED}_{self.entry.entry_id}_{ip}"
        )

    async def _handle_client(
        self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> None:
        """Handle a connected Airnut TCP client."""
        self._enable_keepalive(writer.get_extra_info("socket"))
        peername = writer.get_extra_info("peername")
        ip = peername[0] if isinstance(peername, tuple) and peername else "unknown"
        _LOGGER.info("Airnut client (%s) connected", ip)

        pending_offline = self._offline_tasks.pop(ip, None)
        if pending_offline is not None:
            pending_offline.cancel()

        is_new_device = ip not in self.data
        if is_new_device:
            self.data[ip] = AirnutDeviceData(
                weather=self._weather_status, connected=True
            )
        else:
            self.data[ip].connected = True
            self.data[ip].weather = self._weather_status

        old_writer = self._clients.get(ip)
        self._clients[ip] = writer
        if old_writer is not None and old_writer is not writer:
            await self._async_close_writer(old_writer)

        if is_new_device:
            self._dispatch_device_new(ip)
        else:
            self._dispatch_data_updated(ip)

        if not await self._async_write_to_client(ip, writer, self._build_weather_msg()):
            await self._cleanup_client(ip, writer)
            return

        self._create_bg_task(self._async_initial_detect(ip, writer))

        buffer = ""
        try:
            while True:
                chunk = await reader.read(4096)
                if not chunk:
                    break
                buffer += chunk.decode("utf-8", errors="ignore")
                if len(buffer) > MAX_BUFFER_BYTES:
                    _LOGGER.warning("Buffer overflow from Airnut %s; resetting buffer", ip)
                    buffer = ""
                    continue

                parts = LINE_SPLIT_RE.split(buffer)
                complete_segments = parts[:-1]
                tail = parts[-1]

                for segment in complete_segments:
                    segment = segment.strip()
                    if segment:
                        await self._process_message(ip, writer, segment)

                tail_stripped = tail.strip()
                if not tail_stripped:
                    buffer = ""
                else:
                    parsed = self._try_parse_json(tail_stripped)
                    if parsed is not None:
                        await self._handle_json_message(ip, writer, parsed)
                        buffer = ""
                    else:
                        buffer = tail
        except (OSError, ConnectionError, asyncio.CancelledError) as err:
            _LOGGER.debug("Airnut client (%s) connection closed: %s", ip, err)
        finally:
            await self._cleanup_client(ip, writer)

    async def _async_mark_offline_after_grace(self, ip: str) -> None:
        """Wait for grace period before marking a disconnected device offline."""
        try:
            if self.offline_grace_seconds > 0:
                await asyncio.sleep(self.offline_grace_seconds)
        except asyncio.CancelledError:
            return
        finally:
            if self._offline_tasks.get(ip) is asyncio.current_task():
                self._offline_tasks.pop(ip, None)

        if ip not in self._clients and ip in self.data:
            self.data[ip].connected = False
            self._dispatch_data_updated(ip)
            _LOGGER.info("Airnut client (%s) marked offline", ip)

    async def _cleanup_client(self, ip: str, writer: asyncio.StreamWriter) -> None:
        """Close writer and schedule offline state if this is still the active client."""
        await self._async_close_writer(writer)
        if self._clients.get(ip) is writer:
            del self._clients[ip]
            _LOGGER.info("Airnut client (%s) disconnected", ip)
            if ip in self.data:
                existing = self._offline_tasks.pop(ip, None)
                if existing is not None:
                    existing.cancel()
                self._offline_tasks[ip] = self.hass.async_create_task(
                    self._async_mark_offline_after_grace(ip)
                )

    @staticmethod
    def _try_parse_json(raw: str) -> dict[str, Any] | None:
        """Parse JSON text into a dict, returning None on invalid or non-dict payloads."""
        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            return None
        return data if isinstance(data, dict) else None

    async def _process_message(
        self, ip: str, writer: asyncio.StreamWriter, raw: str
    ) -> None:
        """Parse and handle a single JSON message string."""
        parsed = self._try_parse_json(raw)
        if parsed is None:
            _LOGGER.debug("Ignoring malformed JSON from %s: %s", ip, raw)
            return
        await self._handle_json_message(ip, writer, parsed)

    async def _handle_json_message(
        self, ip: str, writer: asyncio.StreamWriter, payload: dict[str, Any]
    ) -> None:
        """Dispatch a parsed Airnut protocol message."""
        common = payload.get("common")
        if not isinstance(common, dict):
            return
        protocol = common.get("protocol")

        if protocol == "login":
            ack = json.dumps(
                {"common": {"data": {}, "code": 0, "protocol": "login"}}
            ).encode("utf-8")
            await self._async_write_to_client(ip, writer, ack)
        elif protocol == "post":
            param = payload.get("param")
            if not isinstance(param, dict):
                return
            try:
                device_data = self.data.setdefault(ip, AirnutDeviceData(connected=True))
                device_data.pm25 = int(param["pm25"])
                device_data.temperature = round(float(param["t"]), 1)
                device_data.humidity = round(float(param["h"]), 1)
                device_data.battery = int(param["battery"])
                device_data.weather = self._weather_status
                device_data.last_update = dt_util.now().strftime("%Y-%m-%d %H:%M:%S")
                device_data.connected = True
            except (KeyError, TypeError, ValueError) as err:
                _LOGGER.warning("Invalid post payload from %s: %s (%s)", ip, param, err)
                return
            _LOGGER.debug("Updated Airnut %s data: %s", ip, device_data)
            self._dispatch_data_updated(ip)
        elif protocol == "heartbeat":
            await self._async_write_to_client(ip, writer, self._build_weather_msg())

    async def async_send_detect(
        self, ip: str | None = None, fromhost: str = "interval"
    ) -> bool:
        """Send a detect command to one specific device IP or all connected devices."""
        msg = self._build_detect_msg(fromhost)
        if ip is not None:
            writer = self._clients.get(ip)
            if writer is None:
                _LOGGER.debug("Cannot send detect: Airnut %s is not connected", ip)
                return False
            return await self._async_write_to_client(ip, writer, msg)

        sent_any = False
        for client_ip, writer in list(self._clients.items()):
            if await self._async_write_to_client(client_ip, writer, msg):
                sent_any = True
        return sent_any

    async def _async_periodic_detect(self, _now: datetime) -> None:
        """Periodic detect callback respecting night quiet hours."""
        if self.night_dnd:
            now_time = dt_util.now().time().replace(microsecond=0)
            if is_in_night_window(now_time, self.night_start, self.night_end):
                _LOGGER.debug("Skipping Airnut detect during night DND window")
                return
        await self.async_send_detect(fromhost="interval")

    async def _async_fetch_weather(self, _now: datetime | None = None) -> None:
        """Fetch live weather from Amap API and update cached weather state."""
        if not self.amap_key:
            return

        session = async_get_clientsession(self.hass)
        params = {
            "city": self.weather_code,
            "key": self.amap_key,
            "extensions": "base",
        }
        try:
            async with session.get(
                AMAP_WEATHER_URL,
                params=params,
                headers=AMAP_HEADERS,
                timeout=aiohttp.ClientTimeout(total=10),
            ) as resp:
                if resp.status != 200:
                    _LOGGER.warning("Amap API HTTP error: %s", resp.status)
                    return
                payload = await resp.json(content_type=None)
        except (aiohttp.ClientError, TimeoutError, ValueError) as err:
            _LOGGER.error("Error fetching weather from Amap: %s", err)
            return

        if payload.get("status") != "1" or not payload.get("lives"):
            _LOGGER.warning(
                "Amap API returned error: %s", payload.get("info", "Unknown error")
            )
            return

        weather_str = str(payload["lives"][0].get("weather", "未知"))
        self._weather_status = weather_str
        self._weather_state = WEATHER_MAPPING.get(weather_str, 1)
        _LOGGER.debug(
            "Updated Amap weather: %s (code=%s)", self._weather_status, self._weather_state
        )

        for ip, device_data in self.data.items():
            if device_data.connected:
                device_data.weather = self._weather_status
                self._dispatch_data_updated(ip)
