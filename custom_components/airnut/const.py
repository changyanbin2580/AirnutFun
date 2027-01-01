"""Constants for the Airnut Fun integration."""

from homeassistant.const import Platform

DOMAIN = "airnut"
VERSION = "3.0.5"
ISSUE_URL = "https://github.com/billhu1996/Airnut/issues"
ISSUE_URL2 = "https://github.com/zllikey/AirnutFun/issues"

# Configuration keys
CONF_SCAN_INTERVAL = "scan_interval"
CONF_NIGHT_DND = "night_dnd"
CONF_IS_NIGHT_UPDATE = "is_night_update"
CONF_NIGHT_START = "night_start_hour"
CONF_NIGHT_END = "night_end_hour"
CONF_WEATHER_CODE = "weather_code"
CONF_LEGACY_WEATHER_CODE = "weathe_code"
CONF_WEATHER_INTERVAL = "weather_interval"
CONF_AMAP_KEY = "amap_key"
CONF_DEVICES = "devices"

# Defaults
DEFAULT_HOST = "0.0.0.0"
DEFAULT_PORT = 10512
DEFAULT_SCAN_INTERVAL = 600
DEFAULT_NIGHT_DND = False
DEFAULT_IS_NIGHT_UPDATE = True
DEFAULT_NIGHT_START = "23:00:00"
DEFAULT_NIGHT_END = "06:00:00"
DEFAULT_WEATHER_CODE = "110000"
DEFAULT_WEATHER_INTERVAL = 600
OFFLINE_GRACE_SECONDS = 30

# Sensor / attribute keys
ATTR_TEMPERATURE = "temperature"
ATTR_HUMIDITY = "humidity"
ATTR_PM25 = "pm25"
ATTR_BATTERY = "battery"
ATTR_WEATHER = "weather"
ATTR_TIME = "time"

# Dispatcher signals
SIGNAL_DEVICE_NEW = f"{DOMAIN}_device_new"
SIGNAL_DATA_UPDATED = f"{DOMAIN}_data_updated"

# Amap weather phenomenon -> Airnut display weather code
WEATHER_MAPPING: dict[str, int] = {
    "晴": 0,
    "多云": 1,
    "阴": 2,
    "阵雨": 3,
    "雷阵雨": 3,
    "雷阵雨伴有冰雹": 3,
    "雨夹雪": 6,
    "小雨": 3,
    "中雨": 3,
    "大雨": 3,
    "暴雨": 3,
    "大暴雨": 3,
    "特大暴雨": 3,
    "阵雪": 5,
    "小雪": 5,
    "中雪": 5,
    "大雪": 5,
    "暴雪": 5,
    "雾": 2,
    "冻雨": 6,
    "沙尘暴": 2,
    "浮尘": 2,
    "扬沙": 2,
    "强沙尘暴": 2,
    "霾": 2,
    "未知": 1,
    "雪": 6,
}

PLATFORMS: list[Platform] = [Platform.SENSOR, Platform.BUTTON]
