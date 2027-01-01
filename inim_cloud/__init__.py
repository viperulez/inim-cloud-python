"""INIM Cloud Python client library."""

from inim_cloud.client import (
    AREA_ARMED,
    AREA_DISARMED,
    AUTH_ERROR_CODES,
    BYPASS_BYPASS,
    BYPASS_NORMAL,
    DEFAULT_API_URL,
    DEFAULT_TIMEOUT,
    DEFAULT_WS_URL,
    OUTPUT_OFF,
    OUTPUT_ON,
    OUTPUT_VALUE,
    InimAuthError,
    InimCloud,
    InimCloudError,
    InimRateLimitError,
)

__all__ = [
    "InimCloud",
    "InimCloudError",
    "InimAuthError",
    "InimRateLimitError",
    "DEFAULT_API_URL",
    "DEFAULT_WS_URL",
    "DEFAULT_TIMEOUT",
    "AUTH_ERROR_CODES",
    "AREA_ARMED",
    "AREA_DISARMED",
    "BYPASS_NORMAL",
    "BYPASS_BYPASS",
    "OUTPUT_ON",
    "OUTPUT_OFF",
    "OUTPUT_VALUE",
]

__version__ = "1.0.0"
