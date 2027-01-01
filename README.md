# inim-cloud-python

Async Python client for the **INIM Cloud** alarm system API (`api.inimcloud.com`).

Standalone library + CLI — not tied to Home Assistant or any other framework.

## Features

- **52 API methods** — full coverage of the INIM Cloud REST API
- **WebSocket real-time events** — zone/area status, thermostat, inspection
- **Automatic authentication** — transparent token refresh on expiry
- **Async/await** — built on `aiohttp`, integrates with any asyncio app
- **CLI included** — `inim-cloud` command for quick operations

## Supported Operations

| Category | Methods |
|---|---|
| **Auth** | RegisterClient, RefreshToken, RenewToken |
| **Devices** | GetDevicesExtended, GetDeviceUsers, GetDeviceEvents, GetDeviceEventMedia |
| **Alarm** | ActivateScenario, ActivateHomeScenario, ActivateGroup, InsertAreas, InsertZone, CheckArmPartitions |
| **Outputs** | ActivateOutputs, SetOutputValues |
| **Polling** | RequestPoll, RequestZoneRealtime, RequestPeripheralStatus |
| **Status** | ReadStatus, ReadUnreadyZones, ReadLogEntries |
| **Codes** | ManageCode, GetDefaultPin, SetPin |
| **Config** | GetConfiguration, SaveConfiguration, SetDeviceOrder, SetControlledBy |
| **Thermostat** | GetThermostatPresets, SetThermostat, SetThermostatPreset |
| **User** | GetUserInfo, GetUserNotifications, GetUserNotificationCounters, SetUserNotificationRead |
| **Bind** | BindUserBegin, BindUserComplete, BindRequests |
| **Objects** | SetObjectContainer, SetObjectOrder, DeleteObjectContainer |
| **Documents** | GetDocuments, AcceptDocuments |
| **Service** | AcceptServiceRequest |
| **Sound** | GetSoundPrefs |
| **Avatar** | SetImage, DeleteAvatar |
| **Video/NVR** | SaveFile, DeleteFile |
| **Push** | PushToken, SendAppCallback |
| **WebSocket** | WebSocketStart (real-time events) |

## Supported Panels

All INIM panels connected to INIM Cloud, including:
- **SmartLiving** 505, 515, 1050, 10100
- **Prime** series
- **Ovvio** (domotics)

## Installation

```bash
pip install inim-cloud
```

Or from source:

```bash
git clone https://github.com/viperulez/inim-cloud-python.git
cd inim-cloud-python
pip install -e .
```

## Quick Start

### Library

```python
import asyncio
from inim_cloud import InimCloud

async def main():
    async with InimCloud("user@example.com", "password") as client:
        # Get all devices
        devices = await client.get_devices()
        for dev in devices:
            panel = dev["Panel"]
            print(f"{panel['Name']} — {panel['ModelFamily']}")

            # Show areas
            for area in panel.get("Areas", []):
                status = "ARMED" if area["Armed"] == 1 else "DISARMED"
                print(f"  {area['Name']}: {status}")

        # Arm using scenario 0 (total)
        await client.arm(device_id=42)

        # Disarm specific areas
        await client.disarm_areas(device_id=42, area_ids=[1, 2], code="1234")

        # Watch real-time events
        async for event in client.events():
            print(event)

asyncio.run(main())
```

### CLI

```bash
# Set credentials
export INIM_USERNAME="user@example.com"
export INIM_PASSWORD="password"

# Panel status
inim-cloud status

# List devices
inim-cloud devices

# Arm/disarm
inim-cloud arm 42
inim-cloud disarm 42
inim-cloud arm 42 --areas 1 2 --code 1234

# Activate scenario
inim-cloud scenario 42 3

# Zone bypass
inim-cloud bypass 42 5 1234
inim-cloud reinstate 42 5 1234

# Outputs
inim-cloud output-on 42 10 1234
inim-cloud output-off 42 10 1234

# Events & logs
inim-cloud events 42
inim-cloud logs 42

# Watch WebSocket events
inim-cloud watch

# Raw API call
inim-cloud raw GetSoundPrefs --params '{"DeviceId": 42}'
```

## API Reference

### Authentication

The client authenticates automatically on the first request.
Token refresh is handled transparently when the server returns an auth error.

```python
client = InimCloud("user@example.com", "password")

# Manual authentication (optional)
data = await client.authenticate()
print(f"Token: {client.token}")
```

### Error Handling

```python
from inim_cloud import InimCloudError, InimAuthError, InimRateLimitError

try:
    await client.get_devices()
except InimAuthError as e:
    print(f"Auth failed: {e} (code {e.code})")
except InimRateLimitError as e:
    print(f"Rate limited: {e}")
except InimCloudError as e:
    print(f"API error: {e} (code {e.code})")
```

### Rate Limits

The `RequestPoll` method is rate-limited by INIM Cloud (~250 calls/day).
`GetDevicesExtended` is not rate-limited and should be preferred for status checks.

### WebSocket Events

Real-time events contain partial state updates with `ZoneList` and `AreaList`:

```python
async for event in client.events():
    for zone in event.get("ZoneList", []):
        print(f"Zone {zone['Id']}: status {zone['Status']}")
    for area in event.get("AreaList", []):
        status = "ARMED" if area["Armed"] == 1 else "DISARMED"
        print(f"Area {area['Id']}: {status}")
```

## Development

```bash
pip install -e ".[dev]"
pytest
```

## Related Projects

- [homeassistant_inim_alarm](https://github.com/Flavien/homeassistant_inim_alarm) — Home Assistant integration using this cloud API
- [inim-smartliving](https://github.com/Skacco/inim-smartliving) — Local TCP protocol library for SmartLiving panels
- [inim-smartliving-protocol](https://github.com/Tizianoz93/inim-smartliving-protocol) — Protocol documentation by Tiziano Zorzo

## License

MIT — see [LICENSE](LICENSE).
