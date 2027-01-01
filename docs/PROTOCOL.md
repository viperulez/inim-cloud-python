# INIM Cloud Protocol Reference

Protocol documentation for the INIM Cloud service used by the **Inim Home** app
(`it.inim.inimutenti`) to manage SmartLiving, Prime, and Ovvio alarm panels.

## Overview

| Component | URL |
|-----------|-----|
| REST API | `https://api.inimcloud.com/` |
| Data/Media | `https://data.inimcloud.com/` |
| WebSocket | `wss://ws.inimcloud.com/events` |
| Push | `https://push.inimcloud.com/api/` |
| Portal | `https://my.inimcloud.com/` |

Test environments follow the pattern `api-test`, `api-pre`, `api-xdebug`.

## REST Transport

All API calls use **HTTP GET** with the entire request body JSON-encoded in the
`?req=` query string parameter. There is no POST body.

### Request Schema

```json
{
  "Method": "<ApiMethodName>",
  "Node": "inimhome",
  "Name": "it.inim.inimutenti",
  "ClientIP": "",
  "ClientId": "<uuid4>",
  "Token": "<session-token>",
  "Params": { ... }
}
```

- **Method**: one of the 52 API method names listed below.
- **Node**: always `"inimhome"` for the Inim Home app.
- **Name**: app package name (`"it.inim.inimutenti"`).
- **ClientIP**: always empty string (server fills it).
- **ClientId**: random UUIDv4 generated per client instance.
- **Token**: empty string `""` for unauthenticated calls (`RegisterClient`), otherwise the session token.
- **Params**: method-specific parameters.

The JSON must use **compact separators** (no spaces): `separators=(",", ":")`.

### HTTP Headers

```
Accept: */*
Accept-Language: it-it
Accept-Encoding: identity
User-Agent: Inim Home/5 CFNetwork/1329 Darwin/21.3.0
```

The app sends an iOS-style User-Agent regardless of the actual platform.

### Response Schema

```json
{
  "Status": 0,
  "ErrMsg": "",
  "Data": { ... }
}
```

- **Status 0**: success. The `Data` field contains the response payload.
- **Status != 0**: error. `ErrMsg` contains a human-readable message.

### Error Codes

| Code | Meaning |
|------|---------|
| 0 | Success |
| 18 | Token expired |
| 19 | Token invalid |
| 20 | Session expired |
| 27 | Authentication required |

Codes 18, 19, 20, 27 all indicate the token must be refreshed. Clear the
stored token and re-authenticate with `RegisterClient`.

### Rate Limiting

- `RequestPoll`: limited to ~250 calls/day per device.
- Other methods: no known rate limits.
- When rate-limited: HTTP 429 or Status field with a "quota" / "too many" error message.

## Authentication

### RegisterClient

Authenticates and returns a session token.

```json
{
  "Method": "RegisterClient",
  "Token": "",
  "Params": {
    "Username": "user@example.com",
    "Password": "secret",
    "ClientId": "<uuid4>",
    "ClientName": "inim_cloud_python",
    "ClientInfo": "{\"name\":\"inim_cloud_python\",\"version\":\"1.0.0\",\"device\":\"Python\",\"brand\":\"Python\",\"platform\":\"linux\"}",
    "Role": "1",
    "Brand": "0"
  }
}
```

- **ClientInfo**: JSON string (double-encoded) with client metadata.
- **Role**: `"1"` for standard user.
- **Brand**: `"0"` for INIM (other values for OEM partners).

Response `Data` contains `Token` (string) and user metadata.

### RefreshToken

Refreshes the current token. No params. Returns new `Token` in `Data`.

### RenewToken

Renews the token (longer-lived). No params. Returns new `Token` in `Data`.

## API Methods Reference

### Device Management

#### GetDevicesExtended

Returns all devices bound to the account with full state.

```json
"Params": { "Info": "16908287" }
```

The `Info` bitmask controls which fields are populated. `16908287` (`0x01020FFF`)
requests all available data. The response `Data` is a list of device objects,
each containing a `Panel` object with areas, zones, scenarios, etc.

**Not rate-limited** — preferred for status polling over `RequestPoll`.

#### GetDeviceUsers

```json
"Params": { "DeviceId": 42 }
```

Returns users associated with the device.

#### GetDeviceEvents

```json
"Params": {
  "DeviceId": 42,
  "EventIds": null,
  "StartDate": "2027-01-01",
  "EndDate": "2027-01-02",
  "StartId": null,
  "EndId": null,
  "Count": 100
}
```

Fetches event log. Either date range or ID range can be used.

#### GetDeviceEventMedia

```json
"Params": { "DeviceId": 42, "MediaId": 123 }
```

Downloads media attached to an event (images from NVR).

### Alarm Control

#### ActivateScenario

```json
"Params": { "DeviceId": 42, "ScenarioId": 0 }
```

Activates a scenario. Known IDs:
- **0**: Total arm
- **1**: Disarm
- **2+**: Custom scenarios (panel-specific)

#### ActivateHomeScenario

```json
"Params": { "DeviceId": 42, "ScenarioId": 3 }
```

Activates a "home" scenario (automation / routine).

#### InsertAreas

Arms or disarms specific areas by ID.

```json
"Params": {
  "AreaIds": [1, 2],
  "Mode": 0,
  "DeviceId": "42",
  "Code": "1234"
}
```

- **Mode = 0**: arm the areas
- **Mode = 3**: disarm the areas

Note: `DeviceId` is sent as a **string** for this method. The `Armed` field
in status responses (1 = armed, 4 = disarmed) is a different concept.

#### CheckArmPartitions

```json
"Params": { "DeviceId": 42, "AreaIds": [1, 2] }
```

Pre-check before arming (Ovvio panels): returns unready zones, open zones, etc.
The response contains an `AreaList` field (note: different name from the request param).

#### ActivateGroup

```json
"Params": { "DeviceId": 42, "GroupId": 1 }
```

Activates a group of outputs.

#### ActivateOutputs

```json
"Params": { "DeviceId": 42, "Outputs": [1, 2, 3] }
```

Activates a list of outputs.

### Zone Operations

#### InsertZone

Controls a single zone: bypass, reinstate, or toggle output.

```json
"Params": {
  "ZoneId": 5,
  "Mode": 3,
  "DeviceId": "42",
  "Code": "1234",
  "Value": 1
}
```

Mode values:
- **0**: Normal (reinstate a bypassed zone, or turn output ON)
- **3**: Bypass zone, or turn output OFF

Value:
- **0**: For bypass/reinstate operations
- **1**: For output on/off operations

Note: `DeviceId` is sent as a **string** for `InsertZone` and `InsertAreas`.

### Output Operations

#### SetOutputValues

```json
"Params": {
  "DeviceId": 42,
  "Outputs": [{"Id": 10, "Value": 1}]
}
```

Sets multiple output values at once.

### Polling & Status

#### RequestPoll

```json
"Params": { "DeviceId": 42, "PollType": 5 }
```

Forces the cloud to poll the physical panel for fresh data. Rate-limited
(~250/day). PollType 5 is the standard full poll.

#### RequestZoneRealtime

```json
"Params": { "DeviceId": 42 }
```

Requests real-time zone status updates.

#### RequestPeripheralStatus

```json
"Params": { "DeviceId": 42 }
```

Requests peripheral device status (expanders, keypads, etc.).

#### ReadStatus

```json
"Params": { "DeviceId": 42 }
```

Reads the cached panel status from the cloud.

#### ReadUnreadyZones

```json
"Params": { "DeviceId": 42 }
```

Returns zones that are not ready (open, tampered, etc.).

#### ReadLogEntries

```json
"Params": {
  "DeviceId": 42,
  "StartDate": "2027-01-01",
  "EndDate": "2027-01-02",
  "StartId": null,
  "EndId": null,
  "Count": 100
}
```

Reads log entries from the panel buffer.

### User & Code Management

#### GetUserInfo

No params. Returns current user profile and permissions.

#### ManageCode

```json
"Params": {
  "DeviceId": 42,
  "CodeIndex": 1,
  "OldCode": "1234",
  "NewCode": "5678"
}
```

Changes a panel code at the given index.

#### GetDefaultPin

```json
"Params": { "DeviceId": 42 }
```

Returns the default PIN for the device.

#### SetPin

```json
"Params": { "DeviceId": 42, "Pin": "1234", "Code": "5678" }
```

Sets the cloud-side PIN for the device.

### Notifications

#### GetUserNotifications

No params. Returns the user's notification list.

#### GetUserNotificationCounters

No params. Returns unread notification counts.

#### SetUserNotificationRead

```json
"Params": { "NotificationIds": [1, 2, 3] }
```

Marks notifications as read.

### Configuration

#### GetConfiguration

```json
"Params": { "DeviceId": 42 }
```

Returns the device configuration.

#### SaveConfiguration

```json
"Params": { "DeviceId": 42, "Configuration": { ... } }
```

Saves configuration changes. The `Configuration` object structure matches
the panel's internal configuration model.

#### SetDeviceOrder

```json
"Params": { "DeviceIds": [42, 43, 44] }
```

Sets the display order of devices in the app.

#### SetControlledBy

```json
"Params": { "DeviceId": 42, "UserId": 1 }
```

Sets which user controls a device.

### Thermostat

#### GetThermostatPresets

```json
"Params": { "DeviceId": 42 }
```

Returns thermostat presets for the device.

#### SetThermostat

```json
"Params": {
  "DeviceId": 42,
  "ThermostatId": 1,
  "Value": 21.5,
  "Mode": 0
}
```

Sets thermostat temperature and mode.

#### SetThermostatPreset

```json
"Params": {
  "DeviceId": 42,
  "ThermostatId": 1,
  "PresetId": 2,
  "Value": 22.0,
  "Mode": 0
}
```

Sets a thermostat preset.

### Device Binding

#### BindUserBegin

```json
"Params": { "DeviceId": 42, "Role": 1 }
```

Initiates binding a user to a device.

#### BindUserComplete

```json
"Params": { "DeviceId": 42, "RequestId": "abc123", "Code": "1234" }
```

Completes the binding process with a confirmation code.

#### BindRequests

No params. Returns pending bind requests.

### Documents & Service

#### GetDocuments

```json
"Params": { "DeviceId": 42 }
```

Returns documents (terms of service, privacy policy, etc.) for the device.

#### AcceptDocuments

```json
"Params": { "DeviceId": 42, "DocumentIds": [1, 2] }
```

Accepts the specified documents.

#### AcceptServiceRequest

```json
"Params": { "DeviceId": 42, "RequestId": "abc123" }
```

Accepts a service request from an installer.

### Sound Preferences

#### GetSoundPrefs

```json
"Params": { "DeviceId": 42 }
```

Returns sound preferences for the device.

### Object Containers

Object containers are generic groupings used by the app UI (rooms, custom groups).

#### SetObjectContainer

```json
"Params": { "DeviceId": 42, "ContainerId": 1, "Context": { ... } }
```

Creates or updates an object container.

#### SetObjectOrder

```json
"Params": { "DeviceId": 42, "ContainerIds": [1, 2, 3] }
```

Sets the display order of containers.

#### DeleteObjectContainer

```json
"Params": { "DeviceId": 42, "ContainerId": 1 }
```

Deletes an object container.

### Avatar

#### SetImage

```json
"Params": { "DeviceId": 42, "ImageData": "<base64>" }
```

Sets the device avatar image (base64-encoded).

#### DeleteAvatar

```json
"Params": { "DeviceId": 42 }
```

Deletes the device avatar.

### Push Notifications

#### PushToken

```json
"Params": { "Token": "<fcm-token>", "Type": "android", "TTL": 86400 }
```

Registers an FCM push token.

#### SendAppCallback

```json
"Params": { "Devices": [42], "Context": "alarm_event" }
```

Sends an app callback to push-registered devices.

### NVR / Video

#### SaveFile

```json
"Params": { "DeviceId": 42, "FileId": "abc123" }
```

Saves a video file reference.

#### DeleteFile

```json
"Params": { "DeviceId": 42, "FileId": "abc123" }
```

Deletes a video file reference.

## WebSocket Protocol

### Connection

Connect to `wss://ws.inimcloud.com/events?req=<json>` where the JSON follows
the same request schema:

```json
{
  "Node": "inimhome",
  "Name": "it.inim.inimutenti",
  "ClientIP": "",
  "Method": "WebSocketStart",
  "Token": "<session-token>",
  "ClientId": "<uuid4>",
  "Context": null,
  "Params": { "Brand": 0 }
}
```

### Keep-alive

Send `"@ "` (at-sign + space) every ~115 seconds. The server disconnects
after ~120 seconds of inactivity.

### Message Format

Server messages are JSON:

```json
{
  "Type": "EVENT",
  "Data": {
    "Data": "<json-string>"
  }
}
```

The inner `Data` is a JSON string that must be parsed separately. It contains
a `ChangeData` object:

```json
{
  "Zones": [...],
  "Areas": [...],
  "Thermostats": [...],
  "Items": [...],
  "AreaList": [...],
  "ZoneList": [...],
  "ThermostatList": [...],
  "ItemList": [...],
  "OutList": [...]
}
```

- **Full lists** (`Zones`, `Areas`, `Thermostats`, `Items`): complete state snapshots.
- **Delta lists** (`AreaList`, `ZoneList`, `ThermostatList`, `ItemList`, `OutList`): partial updates containing only changed objects.

For status monitoring, the delta lists are typically sufficient.

### Event Latency

Events arrive within 1-3 seconds of a state change on the physical panel.

## Data Models

### Panel (58 fields)

Key fields from `GetDevicesExtended`:

| Field | Type | Description |
|-------|------|-------------|
| DeviceId | int | Unique device identifier |
| Name | string | User-assigned name |
| SerialNumber | string | Panel serial number |
| ModelFamily | string | "SmartLiving", "Prime", "Ovvio" |
| ModelNumber | int | Model variant |
| FirmwareVersionMajor | int | Major FW version |
| FirmwareVersionMinor | int | Minor FW version |
| NetworkStatus | int | 1 = online, 0 = offline |
| ActiveScenario | int | Currently active scenario ID |
| Areas | list | Area objects |
| Zones | list | Zone objects |
| Scenarios | list | Scenario definitions |
| HomeScenarios | list | Home scenario definitions |
| Codes | list | Code slot definitions |
| Thermostats | list | Thermostat objects |

### Area (10 fields)

| Field | Type | Description |
|-------|------|-------------|
| Id | int | Area index |
| Name | string | User-assigned name |
| Armed | int | 1 = armed, 4 = disarmed |
| Alarm | bool | True if alarm active |
| Ready | bool | True if ready to arm |
| Siren | bool | True if siren active |
| LastArm | string | Timestamp of last arm |
| LastDisarm | string | Timestamp of last disarm |
| Zones | list | Zone IDs in this area |
| Scenarios | list | Scenario IDs for this area |

### Zone (23 fields)

| Field | Type | Description |
|-------|------|-------------|
| Id | int | Zone index |
| Name | string | User-assigned name |
| Status | int | 1 = closed, 2 = open |
| Bypass | int | 0 = normal, 3 = bypassed |
| Alarm | bool | True if alarm on this zone |
| Tamper | bool | Tamper detected |
| Fault | bool | Fault detected |
| Battery | bool | Low battery |
| Type | int | Zone type code |
| Areas | list | Area IDs this zone belongs to |

### Event (33 fields)

| Field | Type | Description |
|-------|------|-------------|
| Id | int | Event ID |
| DeviceId | int | Source device |
| Type | int | Event type code |
| SubType | int | Event subtype |
| Date | string | ISO timestamp |
| ZoneId | int | Related zone (if applicable) |
| AreaId | int | Related area (if applicable) |
| UserId | int | User who triggered it |
| Description | string | Human-readable text |

## Supported Panels

All INIM panels with cloud connectivity:

| Family | Models | Local Protocol |
|--------|--------|---------------|
| **SmartLiving** | 505, 515, 1050, 10100 | TCP 5004 (AES-128-CBC optional) |
| **Prime** | 60, 120, 240, PrimeX | TCP 6004 (AES-128-CBC) or HTTP REST |
| **Ovvio** | Domotics line | Cloud only |

## Video Architecture

NVR integration uses multiple protocols:

```
Cloud API (NvrInimCloudApi) ──→ SaveFile / DeleteFile
ONVIF ──→ GetStreamUri / GetProfiles / GetSnapshotUri
PJSIP ──→ ICE / STUN / TURN (NAT traversal)
FFmpeg ──→ H.264/H.265 decode
VaStreaming ──→ RTSP / WebRTC P2P
Content-Type: application/inim-video (proprietary framing)
```

Session parameters include STUN/TURN servers, credentials, SDP, and stream URIs.

## Security Considerations

- All cloud communication uses TLS.
- Authentication is username/password → session token.
- Tokens expire and must be refreshed (auth error codes 18/19/20/27).
- The REST transport embeds the token in the URL query string — avoid logging full URLs.
- Panel codes are sent in plaintext within the TLS channel (no additional encryption).
- The app checks for root/su (`/system/xbin/su`) on Android.
- Local credentials stored in SharedPreferences and Room database (SQLite, unencrypted).

## Comparison with Other Alarm Cloud Protocols

| Feature | INIM Cloud | Tecnoalarm TCS | Tecnoalarm Direct |
|---------|-----------|---------------|-------------------|
| Transport | HTTPS GET + WSS | HTTPS REST + MQTT | TCP + AES-128-CFB |
| Auth | username/password → token | username/password → JWT | passphrase + PIN |
| Real-time | WebSocket | MQTT (EMQX, MQTTv5) | TCP persistent |
| API encoding | JSON in query string | JSON POST body | Binary DLE frames |
| Rate limiting | ~250 polls/day | Unknown | None (local) |
