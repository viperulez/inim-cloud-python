"""INIM Cloud API client.

Async client for the INIM Cloud service (api.inimcloud.com).
Supports authentication, device management, alarm control, zone bypass,
output switching, area arming, and real-time WebSocket events.

The cloud API uses GET requests with JSON-encoded parameters in the
``?req=`` query string.  Responses are JSON with a ``Status`` field
(0 = success) and a ``Data`` payload.
"""

from __future__ import annotations

import asyncio
import json
import logging
import uuid
from typing import Any, AsyncIterator
from urllib.parse import quote

import aiohttp

__all__ = [
    "InimCloud",
    "InimCloudError",
    "InimAuthError",
    "InimRateLimitError",
    "DEFAULT_API_URL",
    "DEFAULT_WS_URL",
    "DEFAULT_TIMEOUT",
]

_log = logging.getLogger(__name__)

DEFAULT_API_URL = "https://api.inimcloud.com/"
DEFAULT_WS_URL = "wss://ws.inimcloud.com/events"
DEFAULT_TIMEOUT = 30.0
WS_PING_INTERVAL = 115
WS_RECONNECT_DELAY = 10

_HEADERS = {
    "Accept": "*/*",
    "Accept-Language": "it-it",
    "Accept-Encoding": "identity",
}

AUTH_ERROR_CODES = frozenset({18, 19, 20, 27})

AREA_DISARMED = 4
AREA_ARMED = 1

BYPASS_NORMAL = 0
BYPASS_BYPASS = 3

OUTPUT_ON = 0
OUTPUT_OFF = 3
OUTPUT_VALUE = 1


class InimCloudError(Exception):
    """Base error for INIM Cloud operations."""

    def __init__(self, message: str, code: int = 0) -> None:
        super().__init__(message)
        self.code = code


class InimAuthError(InimCloudError):
    """Authentication failed or token expired."""


class InimRateLimitError(InimCloudError):
    """The cloud rejected the request due to rate limiting."""


class InimCloud:
    """Async client for the INIM Cloud API.

    Parameters
    ----------
    username : str
        INIM Cloud account email.
    password : str
        INIM Cloud account password.
    session : aiohttp.ClientSession or None
        Optional shared session.  When *None* the client creates and
        owns its own session.
    api_url : str
        Base URL of the REST API.
    ws_url : str
        Base URL of the WebSocket endpoint.
    timeout : float
        HTTP request timeout in seconds.
    """

    def __init__(
        self,
        username: str,
        password: str,
        *,
        session: aiohttp.ClientSession | None = None,
        api_url: str = DEFAULT_API_URL,
        ws_url: str = DEFAULT_WS_URL,
        timeout: float = DEFAULT_TIMEOUT,
    ) -> None:
        self._username = username
        self._password = password
        self._api_url = api_url
        self._ws_url = ws_url
        self._timeout = aiohttp.ClientTimeout(total=timeout)
        self._session = session
        self._owns_session = session is None
        self._token: str | None = None
        self._client_id: str = str(uuid.uuid4())

    # ------------------------------------------------------------------
    # Context manager
    # ------------------------------------------------------------------

    async def __aenter__(self) -> InimCloud:
        return self

    async def __aexit__(self, *exc: object) -> None:
        await self.close()

    async def close(self) -> None:
        """Close the HTTP session if we own it."""
        if self._owns_session and self._session and not self._session.closed:
            await self._session.close()
            self._session = None

    # ------------------------------------------------------------------
    # Low-level transport
    # ------------------------------------------------------------------

    async def _get_session(self) -> aiohttp.ClientSession:
        if self._session is None or self._session.closed:
            self._session = aiohttp.ClientSession(timeout=self._timeout)
            self._owns_session = True
        return self._session

    async def _request(
        self,
        method: str,
        params: dict[str, Any] | None = None,
        *,
        token: str | None = ...,  # type: ignore[assignment]
    ) -> dict[str, Any]:
        """Send one API call and return the parsed ``Data`` payload.

        Raises *InimAuthError* on token errors, *InimRateLimitError* on
        429 / quota, *InimCloudError* on any other API error.
        """
        if token is ...:
            token = self._token

        body: dict[str, Any] = {
            "Method": method,
            "Node": "inimhome",
            "Name": "it.inim.inimutenti",
            "ClientIP": "",
            "ClientId": self._client_id,
            "Token": token or "",
            "Params": params or {},
        }

        req_json = json.dumps(body, separators=(",", ":"))
        url = f"{self._api_url}?req={quote(req_json)}"

        session = await self._get_session()
        _log.debug(">> %s", method)

        try:
            async with session.get(url, headers=_HEADERS) as resp:
                if resp.status == 429:
                    raise InimRateLimitError("HTTP 429", 429)
                resp.raise_for_status()
                data = await resp.json(content_type=None)
        except aiohttp.ClientResponseError as exc:
            if exc.status == 429:
                raise InimRateLimitError("HTTP 429", 429) from None
            raise InimCloudError(
                f"HTTP {exc.status}", exc.status
            ) from None
        except aiohttp.ClientError as exc:
            raise InimCloudError(
                f"Connection error: {type(exc).__name__}"
            ) from None

        status = data.get("Status", -1)
        if status != 0:
            msg = data.get("ErrMsg", "Unknown error")
            if status in AUTH_ERROR_CODES:
                self._token = None
                raise InimAuthError(msg, status)
            lowered = str(msg).lower()
            if "quota" in lowered or "too many" in lowered:
                raise InimRateLimitError(msg, status)
            raise InimCloudError(msg, status)

        _log.debug("<< %s OK", method)
        return data.get("Data", {})

    async def _authed_request(
        self,
        method: str,
        params: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Like ``_request`` but re-authenticates once on token expiry."""
        if not self._token:
            await self.authenticate()
        try:
            return await self._request(method, params)
        except InimAuthError:
            await self.authenticate()
            return await self._request(method, params)

    # ------------------------------------------------------------------
    # Authentication
    # ------------------------------------------------------------------

    @property
    def token(self) -> str | None:
        """Current session token, or *None* if not authenticated."""
        return self._token

    @property
    def client_id(self) -> str:
        """Unique client identifier for this session."""
        return self._client_id

    async def authenticate(self) -> dict[str, Any]:
        """Log in and store the session token.

        Returns the ``Data`` dict which includes ``Token`` and ``TTL``.
        """
        client_info = json.dumps({
            "name": "inim_cloud_python",
            "version": "1.0.0",
            "device": "Python",
            "brand": "Python",
            "platform": "linux",
        }, separators=(",", ":"))

        data = await self._request(
            "RegisterClient",
            {
                "Username": self._username,
                "Password": self._password,
                "ClientId": self._client_id,
                "ClientName": "inim_cloud_python",
                "ClientInfo": client_info,
                "Role": "1",
                "Brand": "0",
            },
            token="",
        )
        self._token = data.get("Token")
        if not self._token:
            raise InimAuthError("No token in response")
        _log.info("Authenticated (TTL %s s)", data.get("TTL"))
        return data

    # ------------------------------------------------------------------
    # Devices
    # ------------------------------------------------------------------

    async def get_devices(self, info: str = "16908287") -> list[dict[str, Any]]:
        """Fetch all devices with extended information.

        *info* is a bitmask that selects which fields are included.
        The default ``"16908287"`` (``0x01020FFF``) requests all known
        sections (areas, zones, scenarios, peripherals, thermostats, ...).
        """
        data = await self._authed_request(
            "GetDevicesExtended",
            {"Info": info},
        )
        return data.get("Devices", [])

    # ------------------------------------------------------------------
    # Alarm control — scenarios
    # ------------------------------------------------------------------

    async def activate_scenario(
        self, device_id: int, scenario_id: int
    ) -> dict[str, Any]:
        """Activate a scenario (arm / disarm / partial)."""
        return await self._authed_request(
            "ActivateScenario",
            {"ScenarioId": scenario_id, "DeviceId": device_id},
        )

    async def arm(self, device_id: int, scenario_id: int = 0) -> dict[str, Any]:
        """Arm all areas using a scenario (default: scenario 0 = total)."""
        return await self.activate_scenario(device_id, scenario_id)

    async def disarm(self, device_id: int, scenario_id: int = 1) -> dict[str, Any]:
        """Disarm using a scenario (default: scenario 1 = disarmed)."""
        return await self.activate_scenario(device_id, scenario_id)

    # ------------------------------------------------------------------
    # Alarm control — per-area
    # ------------------------------------------------------------------

    async def arm_areas(
        self,
        device_id: int,
        area_ids: list[int],
        code: str,
    ) -> dict[str, Any]:
        """Arm specific areas by ID."""
        return await self._authed_request(
            "InsertAreas",
            {
                "AreaIds": area_ids,
                "Mode": 0,
                "DeviceId": str(device_id),
                "Code": code,
            },
        )

    async def disarm_areas(
        self,
        device_id: int,
        area_ids: list[int],
        code: str,
    ) -> dict[str, Any]:
        """Disarm specific areas by ID."""
        return await self._authed_request(
            "InsertAreas",
            {
                "AreaIds": area_ids,
                "Mode": 3,
                "DeviceId": str(device_id),
                "Code": code,
            },
        )

    # ------------------------------------------------------------------
    # Zone operations
    # ------------------------------------------------------------------

    async def bypass_zone(
        self,
        device_id: int,
        zone_id: int,
        code: str,
    ) -> dict[str, Any]:
        """Bypass (exclude) a zone."""
        return await self._authed_request(
            "InsertZone",
            {
                "ZoneId": zone_id,
                "Mode": BYPASS_BYPASS,
                "DeviceId": str(device_id),
                "Code": code,
                "Value": 0,
            },
        )

    async def reinstate_zone(
        self,
        device_id: int,
        zone_id: int,
        code: str,
    ) -> dict[str, Any]:
        """Reinstate (include) a previously bypassed zone."""
        return await self._authed_request(
            "InsertZone",
            {
                "ZoneId": zone_id,
                "Mode": BYPASS_NORMAL,
                "DeviceId": str(device_id),
                "Code": code,
                "Value": 0,
            },
        )

    # ------------------------------------------------------------------
    # Output operations
    # ------------------------------------------------------------------

    async def output_on(
        self,
        device_id: int,
        zone_id: int,
        code: str,
    ) -> dict[str, Any]:
        """Switch an output ON."""
        return await self._authed_request(
            "InsertZone",
            {
                "ZoneId": zone_id,
                "Mode": OUTPUT_ON,
                "DeviceId": str(device_id),
                "Code": code,
                "Value": OUTPUT_VALUE,
            },
        )

    async def output_off(
        self,
        device_id: int,
        zone_id: int,
        code: str,
    ) -> dict[str, Any]:
        """Switch an output OFF."""
        return await self._authed_request(
            "InsertZone",
            {
                "ZoneId": zone_id,
                "Mode": OUTPUT_OFF,
                "DeviceId": str(device_id),
                "Code": code,
                "Value": OUTPUT_VALUE,
            },
        )

    # ------------------------------------------------------------------
    # Home scenarios & groups
    # ------------------------------------------------------------------

    async def activate_home_scenario(
        self, device_id: int, scenario_id: int
    ) -> dict[str, Any]:
        """Activate a home scenario (automation / routine)."""
        return await self._authed_request(
            "ActivateHomeScenario",
            {"ScenarioId": scenario_id, "DeviceId": device_id},
        )

    async def activate_group(
        self, device_id: int, group_id: int
    ) -> dict[str, Any]:
        """Activate a group of outputs."""
        return await self._authed_request(
            "ActivateGroup",
            {"GroupId": group_id, "DeviceId": device_id},
        )

    async def activate_outputs(
        self, device_id: int, outputs: list[dict[str, Any]]
    ) -> dict[str, Any]:
        """Activate multiple outputs at once."""
        return await self._authed_request(
            "ActivateOutputs",
            {"Outputs": outputs, "DeviceId": device_id},
        )

    async def set_output_values(
        self, device_id: int, outputs: list[dict[str, Any]]
    ) -> dict[str, Any]:
        """Set output values (dimmer, RGB, etc.)."""
        return await self._authed_request(
            "SetOutputValues",
            {"Outputs": outputs, "DeviceId": device_id},
        )

    # ------------------------------------------------------------------
    # Polling & real-time
    # ------------------------------------------------------------------

    async def request_poll(self, device_id: int, poll_type: int = 5) -> dict[str, Any]:
        """Ask the cloud to fetch fresh data from the panel.

        Rate-limited by INIM Cloud (~250 calls/day).  *poll_type* 5 is
        the intrusion context used by the official app.
        """
        return await self._authed_request(
            "RequestPoll",
            {"DeviceId": device_id, "Type": poll_type},
        )

    async def request_zone_realtime(
        self, device_id: int
    ) -> dict[str, Any]:
        """Request real-time zone status updates."""
        return await self._authed_request(
            "RequestZoneRealtime",
            {"DeviceId": device_id},
        )

    async def request_peripheral_status(
        self, device_id: int
    ) -> dict[str, Any]:
        """Request peripheral status from the panel."""
        return await self._authed_request(
            "RequestPeripheralStatus",
            {"DeviceId": device_id},
        )

    async def check_arm_partitions(
        self, device_id: int, area_ids: list[int]
    ) -> dict[str, Any]:
        """Check if areas can be armed (Ovvio panels)."""
        return await self._authed_request(
            "CheckArmPartitions",
            {"AreaIds": area_ids, "DeviceId": device_id},
        )

    # ------------------------------------------------------------------
    # Status & logs
    # ------------------------------------------------------------------

    async def read_status(self, device_id: int) -> dict[str, Any]:
        """Read the panel status."""
        return await self._authed_request(
            "ReadStatus",
            {"DeviceId": device_id},
        )

    async def read_unready_zones(self, device_id: int) -> dict[str, Any]:
        """Read zones that are not ready (open / fault)."""
        return await self._authed_request(
            "ReadUnreadyZones",
            {"DeviceId": device_id},
        )

    async def read_log_entries(
        self,
        device_id: int,
        *,
        start_id: int | None = None,
        end_id: int | None = None,
        start_date: str | None = None,
        end_date: str | None = None,
    ) -> dict[str, Any]:
        """Read event log entries from the panel."""
        params: dict[str, Any] = {"DeviceId": device_id}
        if start_id is not None:
            params["StartId"] = start_id
        if end_id is not None:
            params["EndId"] = end_id
        if start_date is not None:
            params["StartDate"] = start_date
        if end_date is not None:
            params["EndDate"] = end_date
        return await self._authed_request("ReadLogEntries", params)

    async def get_device_events(
        self,
        device_id: int,
        *,
        start_date: str | None = None,
        end_date: str | None = None,
    ) -> dict[str, Any]:
        """Get device events from the cloud."""
        params: dict[str, Any] = {"DeviceId": device_id}
        if start_date is not None:
            params["StartDate"] = start_date
        if end_date is not None:
            params["EndDate"] = end_date
        return await self._authed_request("GetDeviceEvents", params)

    async def get_device_event_media(
        self, device_id: int, event_ids: list[int]
    ) -> dict[str, Any]:
        """Get media (snapshots) associated with events."""
        return await self._authed_request(
            "GetDeviceEventMedia",
            {"DeviceId": device_id, "EventIds": event_ids},
        )

    # ------------------------------------------------------------------
    # Token management
    # ------------------------------------------------------------------

    async def refresh_token(self) -> dict[str, Any]:
        """Refresh the current session token."""
        data = await self._request("RefreshToken")
        new_token = data.get("Token")
        if new_token:
            self._token = new_token
        return data

    async def renew_token(self) -> dict[str, Any]:
        """Renew the session token (alternative endpoint)."""
        data = await self._request("RenewToken")
        new_token = data.get("Token")
        if new_token:
            self._token = new_token
        return data

    # ------------------------------------------------------------------
    # User management
    # ------------------------------------------------------------------

    async def get_user_info(self) -> dict[str, Any]:
        """Get the current user's profile information."""
        return await self._authed_request("GetUserInfo")

    async def get_device_users(self, device_id: int) -> dict[str, Any]:
        """Get users associated with a device."""
        return await self._authed_request(
            "GetDeviceUsers",
            {"DeviceId": device_id},
        )

    async def get_user_notifications(self) -> dict[str, Any]:
        """Get user notifications."""
        return await self._authed_request("GetUserNotifications")

    async def get_user_notification_counters(self) -> dict[str, Any]:
        """Get unread notification counters."""
        return await self._authed_request("GetUserNotificationCounters")

    async def set_user_notification_read(
        self, notification_ids: list[int]
    ) -> dict[str, Any]:
        """Mark notifications as read."""
        return await self._authed_request(
            "SetUserNotificationRead",
            {"NotificationIds": notification_ids},
        )

    # ------------------------------------------------------------------
    # Codes & PINs
    # ------------------------------------------------------------------

    async def manage_code(
        self, device_id: int, code_index: int, **kwargs: Any
    ) -> dict[str, Any]:
        """Manage a panel user code."""
        params: dict[str, Any] = {
            "DeviceId": device_id,
            "CodeIndex": code_index,
        }
        params.update(kwargs)
        return await self._authed_request("ManageCode", params)

    async def get_default_pin(self, device_id: int) -> dict[str, Any]:
        """Get the default PIN for a device."""
        return await self._authed_request(
            "GetDefaultPin",
            {"DeviceId": device_id},
        )

    async def set_pin(
        self, device_id: int, pin: str, **kwargs: Any
    ) -> dict[str, Any]:
        """Set or change a PIN on the panel."""
        params: dict[str, Any] = {"DeviceId": device_id, "Pin": pin}
        params.update(kwargs)
        return await self._authed_request("SetPin", params)

    # ------------------------------------------------------------------
    # Configuration
    # ------------------------------------------------------------------

    async def get_configuration(self, device_id: int) -> dict[str, Any]:
        """Get the device configuration."""
        return await self._authed_request(
            "GetConfiguration",
            {"DeviceId": device_id},
        )

    async def save_configuration(
        self, device_id: int, config: dict[str, Any]
    ) -> dict[str, Any]:
        """Save device configuration."""
        return await self._authed_request(
            "SaveConfiguration",
            {"DeviceId": device_id, **config},
        )

    async def set_device_order(
        self, device_ids: list[int]
    ) -> dict[str, Any]:
        """Set the display order of devices."""
        return await self._authed_request(
            "SetDeviceOrder",
            {"DeviceIds": device_ids},
        )

    async def set_controlled_by(
        self, device_id: int, **kwargs: Any
    ) -> dict[str, Any]:
        """Set which entity controls a device component."""
        params: dict[str, Any] = {"DeviceId": device_id}
        params.update(kwargs)
        return await self._authed_request("SetControlledBy", params)

    # ------------------------------------------------------------------
    # Thermostat
    # ------------------------------------------------------------------

    async def get_thermostat_presets(
        self, device_id: int
    ) -> dict[str, Any]:
        """Get thermostat presets."""
        return await self._authed_request(
            "GetThermostatPresets",
            {"DeviceId": device_id},
        )

    async def set_thermostat(
        self, device_id: int, thermostat_id: int, **kwargs: Any
    ) -> dict[str, Any]:
        """Set thermostat parameters (temperature, mode, etc.)."""
        params: dict[str, Any] = {
            "DeviceId": device_id,
            "ThermostatId": thermostat_id,
        }
        params.update(kwargs)
        return await self._authed_request("SetThermostat", params)

    async def set_thermostat_preset(
        self, device_id: int, thermostat_id: int, preset_id: int
    ) -> dict[str, Any]:
        """Activate a thermostat preset."""
        return await self._authed_request(
            "SetThermostatPreset",
            {
                "DeviceId": device_id,
                "ThermostatId": thermostat_id,
                "PresetId": preset_id,
            },
        )

    # ------------------------------------------------------------------
    # Sound preferences
    # ------------------------------------------------------------------

    async def get_sound_prefs(self, device_id: int) -> dict[str, Any]:
        """Get sound/notification preferences for a device."""
        return await self._authed_request(
            "GetSoundPrefs",
            {"DeviceId": device_id},
        )

    # ------------------------------------------------------------------
    # Bind / unbind
    # ------------------------------------------------------------------

    async def bind_user_begin(
        self, device_id: int, user_id: int
    ) -> dict[str, Any]:
        """Begin binding a user to a device."""
        return await self._authed_request(
            "BindUserBegin",
            {"DeviceId": device_id, "UserId": user_id},
        )

    async def bind_user_complete(
        self, device_id: int, user_id: int, **kwargs: Any
    ) -> dict[str, Any]:
        """Complete the user binding process."""
        params: dict[str, Any] = {
            "DeviceId": device_id,
            "UserId": user_id,
        }
        params.update(kwargs)
        return await self._authed_request("BindUserComplete", params)

    async def get_bind_requests(self) -> dict[str, Any]:
        """Get pending bind requests."""
        return await self._authed_request("BindRequests")

    # ------------------------------------------------------------------
    # Documents
    # ------------------------------------------------------------------

    async def get_documents(self, device_id: int) -> dict[str, Any]:
        """Get documents associated with a device."""
        return await self._authed_request(
            "GetDocuments",
            {"DeviceId": device_id},
        )

    async def accept_documents(
        self, device_id: int, document_ids: list[int]
    ) -> dict[str, Any]:
        """Accept / acknowledge documents."""
        return await self._authed_request(
            "AcceptDocuments",
            {"DeviceId": device_id, "DocumentIds": document_ids},
        )

    # ------------------------------------------------------------------
    # Service requests
    # ------------------------------------------------------------------

    async def accept_service_request(
        self, request_id: int, **kwargs: Any
    ) -> dict[str, Any]:
        """Accept a service request from an installer."""
        params: dict[str, Any] = {"RequestId": request_id}
        params.update(kwargs)
        return await self._authed_request("AcceptServiceRequest", params)

    # ------------------------------------------------------------------
    # Object container (rooms, groups, routines)
    # ------------------------------------------------------------------

    async def set_object_container(
        self, device_id: int, container: dict[str, Any]
    ) -> dict[str, Any]:
        """Create or update an object container (room, group, routine)."""
        return await self._authed_request(
            "SetObjectContainer",
            {"DeviceId": device_id, **container},
        )

    async def set_object_order(
        self, device_id: int, container_ids: list[int]
    ) -> dict[str, Any]:
        """Set the display order of object containers."""
        return await self._authed_request(
            "SetObjectOrder",
            {"DeviceId": device_id, "ContainerIds": container_ids},
        )

    async def delete_object_container(
        self, device_id: int, container_id: int
    ) -> dict[str, Any]:
        """Delete an object container."""
        return await self._authed_request(
            "DeleteObjectContainer",
            {"DeviceId": device_id, "ContainerId": container_id},
        )

    # ------------------------------------------------------------------
    # Avatar / images
    # ------------------------------------------------------------------

    async def set_image(
        self, device_id: int, image_data: str, **kwargs: Any
    ) -> dict[str, Any]:
        """Set an image (avatar, zone icon, etc.)."""
        params: dict[str, Any] = {
            "DeviceId": device_id,
            "ImageData": image_data,
        }
        params.update(kwargs)
        return await self._authed_request("SetImage", params)

    async def delete_avatar(self, device_id: int) -> dict[str, Any]:
        """Delete the device avatar."""
        return await self._authed_request(
            "DeleteAvatar",
            {"DeviceId": device_id},
        )

    # ------------------------------------------------------------------
    # Push notifications
    # ------------------------------------------------------------------

    async def push_token(
        self, push_token: str, platform: str = "android"
    ) -> dict[str, Any]:
        """Register a push notification token."""
        return await self._authed_request(
            "PushToken",
            {"Token": push_token, "Platform": platform},
        )

    async def send_app_callback(
        self, callback_data: dict[str, Any]
    ) -> dict[str, Any]:
        """Send an app callback to the cloud."""
        return await self._authed_request("SendAppCallback", callback_data)

    # ------------------------------------------------------------------
    # NVR / video files
    # ------------------------------------------------------------------

    async def save_file(
        self, device_id: int, file_data: dict[str, Any]
    ) -> dict[str, Any]:
        """Save a file (NVR recording, snapshot)."""
        return await self._authed_request(
            "SaveFile",
            {"DeviceId": device_id, **file_data},
        )

    async def delete_file(
        self, device_id: int, file_id: int
    ) -> dict[str, Any]:
        """Delete a file from the NVR."""
        return await self._authed_request(
            "DeleteFile",
            {"DeviceId": device_id, "FileId": file_id},
        )

    # ------------------------------------------------------------------
    # WebSocket
    # ------------------------------------------------------------------

    async def events(
        self,
        *,
        reconnect: bool = True,
    ) -> AsyncIterator[dict[str, Any]]:
        """Yield real-time events from the WebSocket.

        Each yielded dict is the parsed inner ``Data`` payload of an
        ``EVENT`` message, typically containing ``ZoneList`` and/or
        ``AreaList`` arrays with partial state updates.

        With *reconnect=True* (default) the iterator reconnects
        automatically on transient errors.
        """
        while True:
            if not self._token:
                await self.authenticate()

            req_data = {
                "Node": "inimhome",
                "Name": "it.inim.inimutenti",
                "ClientIP": "",
                "Method": "WebSocketStart",
                "Token": self._token,
                "ClientId": self._client_id,
                "Context": None,
                "Params": {"Brand": 0},
            }
            req_json = json.dumps(req_data, separators=(",", ":"))
            url = f"{self._ws_url}?req={quote(req_json)}"

            session = await self._get_session()
            try:
                async with session.ws_connect(url, heartbeat=None) as ws:
                    _log.info("WebSocket connected")
                    ping_task = asyncio.create_task(self._ws_ping(ws))
                    try:
                        async for msg in ws:
                            if msg.type == aiohttp.WSMsgType.TEXT:
                                event = self._parse_ws(msg.data)
                                if event is not None:
                                    yield event
                            elif msg.type in (
                                aiohttp.WSMsgType.CLOSED,
                                aiohttp.WSMsgType.ERROR,
                            ):
                                break
                    finally:
                        ping_task.cancel()
            except (aiohttp.ClientError, asyncio.TimeoutError) as exc:
                _log.warning("WebSocket error: %s", type(exc).__name__)

            if not reconnect:
                return
            _log.info("Reconnecting in %d s …", WS_RECONNECT_DELAY)
            await asyncio.sleep(WS_RECONNECT_DELAY)

    @staticmethod
    async def _ws_ping(ws: aiohttp.ClientWebSocketResponse) -> None:
        """Send keep-alive pings until cancelled."""
        try:
            while True:
                await asyncio.sleep(WS_PING_INTERVAL)
                if not ws.closed:
                    await ws.send_str("@ ")
        except asyncio.CancelledError:
            pass

    @staticmethod
    def _parse_ws(text: str) -> dict[str, Any] | None:
        """Extract the inner event payload from a WebSocket frame."""
        stripped = text.strip()
        if not stripped or not stripped.startswith(("{", "[")):
            return None
        try:
            data = json.loads(stripped)
        except json.JSONDecodeError:
            return None
        if data.get("Type") != "EVENT":
            return None
        inner_str = (data.get("Data") or {}).get("Data")
        if isinstance(inner_str, str):
            try:
                return json.loads(inner_str)
            except json.JSONDecodeError:
                pass
        return None
