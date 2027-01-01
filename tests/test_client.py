"""Tests for the INIM Cloud client library."""

from __future__ import annotations

import asyncio
import json
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from inim_cloud.client import (
    BYPASS_BYPASS,
    BYPASS_NORMAL,
    OUTPUT_OFF,
    OUTPUT_ON,
    OUTPUT_VALUE,
    InimAuthError,
    InimCloud,
    InimCloudError,
    InimRateLimitError,
)


def _ok(data: Any = None) -> dict:
    return {"Status": 0, "ErrMsg": "", "Data": data or {}}


def _err(code: int, msg: str = "Error") -> dict:
    return {"Status": code, "ErrMsg": msg, "Data": {}}


def _auth_response(token: str = "test-token-123") -> dict:
    return _ok({"Token": token, "TTL": 86400})


def _devices_response() -> dict:
    return _ok({
        "Devices": [{
            "Panel": {
                "DeviceId": 42,
                "Name": "Home",
                "SerialNumber": "SN123456",
                "ModelFamily": "SmartLiving",
                "ModelNumber": "1050",
                "FirmwareVersionMajor": 5,
                "FirmwareVersionMinor": 12,
                "NetworkStatus": 1,
                "ActiveScenario": 0,
                "Areas": [
                    {"Id": 1, "Name": "Day", "Armed": 4, "Alarm": False},
                    {"Id": 2, "Name": "Night", "Armed": 1, "Alarm": False},
                ],
                "Zones": [
                    {"Id": 1, "Name": "Front Door", "Status": 1},
                    {"Id": 2, "Name": "Window", "Status": 2},
                ],
                "Scenarios": [
                    {"Id": 0, "Name": "Total", "Active": True},
                    {"Id": 1, "Name": "Disarmed", "Active": False},
                ],
            },
        }],
    })


class _FakeResp:
    """Minimal mock of aiohttp.ClientResponse."""

    def __init__(self, payload: dict, status: int = 200):
        self._payload = payload
        self.status = status

    async def json(self, content_type=None):
        return self._payload

    def raise_for_status(self):
        if self.status >= 400:
            import aiohttp
            raise aiohttp.ClientResponseError(
                request_info=MagicMock(),
                history=(),
                status=self.status,
            )

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        pass


class _FakeSession:
    """Minimal mock of aiohttp.ClientSession that captures calls."""

    def __init__(self, responses: list[_FakeResp | dict]):
        self._responses = []
        for r in responses:
            if isinstance(r, dict):
                self._responses.append(_FakeResp(r))
            else:
                self._responses.append(r)
        self._call_idx = 0
        self.calls: list[dict] = []
        self.closed = False

    def get(self, url: str, **kwargs) -> _FakeResp:
        req_data = self._extract_req(url)
        self.calls.append({"url": url, "method": req_data.get("Method", ""), "params": req_data.get("Params", {})})
        resp = self._responses[min(self._call_idx, len(self._responses) - 1)]
        self._call_idx += 1
        return resp

    async def ws_connect(self, url, **kwargs):
        raise NotImplementedError("WS not mocked here")

    async def close(self):
        self.closed = True

    @staticmethod
    def _extract_req(url: str) -> dict:
        from urllib.parse import unquote
        import re
        match = re.search(r'\?req=(.+)', url)
        if match:
            return json.loads(unquote(match.group(1)))
        return {}


def _make_session(*payloads: dict) -> _FakeSession:
    return _FakeSession(list(payloads))


class TestAuthentication:
    async def test_authenticate_stores_token(self):
        session = _make_session(_auth_response("abc"))
        async with InimCloud("user@test.com", "pass", session=session) as client:
            await client.authenticate()
            assert client.token == "abc"

    async def test_authenticate_no_token_raises(self):
        session = _make_session(_ok({}))
        async with InimCloud("user@test.com", "pass", session=session) as client:
            with pytest.raises(InimAuthError, match="No token"):
                await client.authenticate()

    async def test_auth_error_codes_clear_token(self):
        session = _make_session(
            _auth_response("tok1"),
            _err(18, "Token expired"),
            _auth_response("tok2"),
            _err(19, "Invalid token"),
            _auth_response("tok3"),
            _err(20, "Token revoked"),
        )
        async with InimCloud("user@test.com", "pass", session=session) as client:
            await client.authenticate()
            assert client.token == "tok1"
            with pytest.raises(InimAuthError):
                await client._request("Test")

    async def test_client_id_is_uuid(self):
        client = InimCloud("user", "pass")
        assert len(client.client_id) == 36
        assert client.client_id.count("-") == 4
        await client.close()

    async def test_token_initially_none(self):
        client = InimCloud("user", "pass")
        assert client.token is None
        await client.close()


class TestRequestFormat:
    async def test_request_body_structure(self):
        session = _make_session(_auth_response())
        async with InimCloud("user@test.com", "pass", session=session) as client:
            await client.authenticate()

        call = session.calls[0]
        assert call["method"] == "RegisterClient"
        assert "Username" in call["params"]
        assert "Password" in call["params"]
        assert "ClientId" in call["params"]

    async def test_node_is_inimhome(self):
        session = _make_session(_auth_response())
        async with InimCloud("user@test.com", "pass", session=session) as client:
            await client.authenticate()

        url = session.calls[0]["url"]
        req_data = session._extract_req(url)
        assert req_data["Node"] == "inimhome"
        assert req_data["Name"] == "it.inim.inimutenti"
        assert req_data["ClientIP"] == ""

    async def test_json_uses_compact_separators(self):
        session = _make_session(_auth_response())
        async with InimCloud("user@test.com", "pass", session=session) as client:
            await client.authenticate()

        url = session.calls[0]["url"]
        from urllib.parse import unquote
        decoded = unquote(url.split("?req=")[1])
        assert ", " not in decoded
        assert ": " not in decoded


class TestDevices:
    async def test_get_devices(self):
        session = _make_session(_auth_response(), _devices_response())
        async with InimCloud("user@test.com", "pass", session=session) as client:
            devices = await client.get_devices()
            assert len(devices) == 1
            panel = devices[0]["Panel"]
            assert panel["DeviceId"] == 42
            assert panel["Name"] == "Home"
            assert len(panel["Areas"]) == 2
            assert len(panel["Zones"]) == 2

    async def test_get_devices_empty(self):
        session = _make_session(_auth_response(), _ok({"Devices": []}))
        async with InimCloud("user@test.com", "pass", session=session) as client:
            devices = await client.get_devices()
            assert devices == []

    async def test_get_devices_sends_info_param(self):
        session = _make_session(_auth_response(), _devices_response())
        async with InimCloud("user@test.com", "pass", session=session) as client:
            await client.get_devices("12345")

        assert session.calls[1]["params"]["Info"] == "12345"


class TestAlarmControl:
    async def test_activate_scenario(self):
        session = _make_session(_auth_response(), _ok())
        async with InimCloud("user@test.com", "pass", session=session) as client:
            await client.activate_scenario(42, 0)

        call = session.calls[1]
        assert call["method"] == "ActivateScenario"
        assert call["params"]["ScenarioId"] == 0
        assert call["params"]["DeviceId"] == 42

    async def test_arm_uses_scenario_0(self):
        session = _make_session(_auth_response(), _ok())
        async with InimCloud("user@test.com", "pass", session=session) as client:
            await client.arm(42)

        assert session.calls[1]["method"] == "ActivateScenario"
        assert session.calls[1]["params"]["ScenarioId"] == 0

    async def test_arm_custom_scenario(self):
        session = _make_session(_auth_response(), _ok())
        async with InimCloud("user@test.com", "pass", session=session) as client:
            await client.arm(42, scenario_id=3)

        assert session.calls[1]["params"]["ScenarioId"] == 3

    async def test_disarm_uses_scenario_1(self):
        session = _make_session(_auth_response(), _ok())
        async with InimCloud("user@test.com", "pass", session=session) as client:
            await client.disarm(42)

        assert session.calls[1]["params"]["ScenarioId"] == 1

    async def test_arm_areas(self):
        session = _make_session(_auth_response(), _ok())
        async with InimCloud("user@test.com", "pass", session=session) as client:
            await client.arm_areas(42, [1, 2], "1234")

        call = session.calls[1]
        assert call["method"] == "InsertAreas"
        assert call["params"]["AreaIds"] == [1, 2]
        assert call["params"]["Mode"] == 0
        assert call["params"]["Code"] == "1234"

    async def test_disarm_areas(self):
        session = _make_session(_auth_response(), _ok())
        async with InimCloud("user@test.com", "pass", session=session) as client:
            await client.disarm_areas(42, [1], "1234")

        assert session.calls[1]["params"]["Mode"] == 3

    async def test_activate_home_scenario(self):
        session = _make_session(_auth_response(), _ok())
        async with InimCloud("user@test.com", "pass", session=session) as client:
            await client.activate_home_scenario(42, 5)

        assert session.calls[1]["method"] == "ActivateHomeScenario"
        assert session.calls[1]["params"]["ScenarioId"] == 5

    async def test_activate_group(self):
        session = _make_session(_auth_response(), _ok())
        async with InimCloud("user@test.com", "pass", session=session) as client:
            await client.activate_group(42, 3)

        assert session.calls[1]["method"] == "ActivateGroup"
        assert session.calls[1]["params"]["GroupId"] == 3

    async def test_activate_outputs(self):
        session = _make_session(_auth_response(), _ok())
        async with InimCloud("user@test.com", "pass", session=session) as client:
            await client.activate_outputs(42, [{"Id": 1, "Value": 1}])

        assert session.calls[1]["method"] == "ActivateOutputs"

    async def test_check_arm_partitions(self):
        session = _make_session(_auth_response(), _ok())
        async with InimCloud("user@test.com", "pass", session=session) as client:
            await client.check_arm_partitions(42, [1, 2])

        assert session.calls[1]["method"] == "CheckArmPartitions"


class TestZoneOperations:
    async def test_bypass_zone(self):
        session = _make_session(_auth_response(), _ok())
        async with InimCloud("user@test.com", "pass", session=session) as client:
            await client.bypass_zone(42, 5, "1234")

        call = session.calls[1]
        assert call["method"] == "InsertZone"
        assert call["params"]["ZoneId"] == 5
        assert call["params"]["Mode"] == BYPASS_BYPASS
        assert call["params"]["Value"] == 0

    async def test_reinstate_zone(self):
        session = _make_session(_auth_response(), _ok())
        async with InimCloud("user@test.com", "pass", session=session) as client:
            await client.reinstate_zone(42, 5, "1234")

        assert session.calls[1]["params"]["Mode"] == BYPASS_NORMAL


class TestOutputOperations:
    async def test_output_on(self):
        session = _make_session(_auth_response(), _ok())
        async with InimCloud("user@test.com", "pass", session=session) as client:
            await client.output_on(42, 10, "1234")

        call = session.calls[1]
        assert call["params"]["Mode"] == OUTPUT_ON
        assert call["params"]["Value"] == OUTPUT_VALUE

    async def test_output_off(self):
        session = _make_session(_auth_response(), _ok())
        async with InimCloud("user@test.com", "pass", session=session) as client:
            await client.output_off(42, 10, "1234")

        call = session.calls[1]
        assert call["params"]["Mode"] == OUTPUT_OFF
        assert call["params"]["Value"] == OUTPUT_VALUE

    async def test_set_output_values(self):
        session = _make_session(_auth_response(), _ok())
        async with InimCloud("user@test.com", "pass", session=session) as client:
            await client.set_output_values(42, [{"Id": 1, "Value": 50}])

        assert session.calls[1]["method"] == "SetOutputValues"


class TestPolling:
    async def test_request_poll(self):
        session = _make_session(_auth_response(), _ok())
        async with InimCloud("user@test.com", "pass", session=session) as client:
            await client.request_poll(42)

        call = session.calls[1]
        assert call["method"] == "RequestPoll"
        assert call["params"]["DeviceId"] == 42
        assert call["params"]["Type"] == 5

    async def test_request_poll_custom_type(self):
        session = _make_session(_auth_response(), _ok())
        async with InimCloud("user@test.com", "pass", session=session) as client:
            await client.request_poll(42, poll_type=3)

        assert session.calls[1]["params"]["Type"] == 3


class TestStatusAndLogs:
    async def test_read_status(self):
        session = _make_session(_auth_response(), _ok({"Online": True}))
        async with InimCloud("user@test.com", "pass", session=session) as client:
            result = await client.read_status(42)
            assert result["Online"] is True

    async def test_read_unready_zones(self):
        session = _make_session(_auth_response(), _ok({"Zones": [1, 3]}))
        async with InimCloud("user@test.com", "pass", session=session) as client:
            result = await client.read_unready_zones(42)
            assert result["Zones"] == [1, 3]

    async def test_read_log_entries_with_dates(self):
        session = _make_session(_auth_response(), _ok({"Entries": []}))
        async with InimCloud("user@test.com", "pass", session=session) as client:
            await client.read_log_entries(42, start_date="2027-01-01")

        params = session.calls[1]["params"]
        assert params["StartDate"] == "2027-01-01"
        assert "EndDate" not in params

    async def test_read_log_entries_with_ids(self):
        session = _make_session(_auth_response(), _ok({"Entries": []}))
        async with InimCloud("user@test.com", "pass", session=session) as client:
            await client.read_log_entries(42, start_id=100, end_id=200)

        params = session.calls[1]["params"]
        assert params["StartId"] == 100
        assert params["EndId"] == 200

    async def test_get_device_events(self):
        session = _make_session(_auth_response(), _ok({"Events": []}))
        async with InimCloud("user@test.com", "pass", session=session) as client:
            await client.get_device_events(42)

        assert session.calls[1]["method"] == "GetDeviceEvents"

    async def test_get_device_event_media(self):
        session = _make_session(_auth_response(), _ok({"Media": []}))
        async with InimCloud("user@test.com", "pass", session=session) as client:
            await client.get_device_event_media(42, [1, 2, 3])

        assert session.calls[1]["method"] == "GetDeviceEventMedia"
        assert session.calls[1]["params"]["EventIds"] == [1, 2, 3]

    async def test_request_zone_realtime(self):
        session = _make_session(_auth_response(), _ok())
        async with InimCloud("user@test.com", "pass", session=session) as client:
            await client.request_zone_realtime(42)

        assert session.calls[1]["method"] == "RequestZoneRealtime"

    async def test_request_peripheral_status(self):
        session = _make_session(_auth_response(), _ok())
        async with InimCloud("user@test.com", "pass", session=session) as client:
            await client.request_peripheral_status(42)

        assert session.calls[1]["method"] == "RequestPeripheralStatus"


class TestUserManagement:
    async def test_get_user_info(self):
        session = _make_session(_auth_response(), _ok({"Email": "test@test.com"}))
        async with InimCloud("user@test.com", "pass", session=session) as client:
            result = await client.get_user_info()
            assert result["Email"] == "test@test.com"

    async def test_get_device_users(self):
        session = _make_session(_auth_response(), _ok({"Users": []}))
        async with InimCloud("user@test.com", "pass", session=session) as client:
            result = await client.get_device_users(42)
            assert "Users" in result

    async def test_get_user_notifications(self):
        session = _make_session(_auth_response(), _ok({"Items": []}))
        async with InimCloud("user@test.com", "pass", session=session) as client:
            result = await client.get_user_notifications()
            assert "Items" in result

    async def test_get_user_notification_counters(self):
        session = _make_session(_auth_response(), _ok({"Unread": 3}))
        async with InimCloud("user@test.com", "pass", session=session) as client:
            result = await client.get_user_notification_counters()
            assert result["Unread"] == 3

    async def test_set_user_notification_read(self):
        session = _make_session(_auth_response(), _ok())
        async with InimCloud("user@test.com", "pass", session=session) as client:
            await client.set_user_notification_read([1, 2])

        assert session.calls[1]["params"]["NotificationIds"] == [1, 2]


class TestTokenManagement:
    async def test_refresh_token_updates(self):
        session = _make_session(_auth_response("old"), _ok({"Token": "new"}))
        async with InimCloud("user@test.com", "pass", session=session) as client:
            await client.authenticate()
            assert client.token == "old"
            await client.refresh_token()
            assert client.token == "new"

    async def test_renew_token_updates(self):
        session = _make_session(_auth_response("old"), _ok({"Token": "renewed"}))
        async with InimCloud("user@test.com", "pass", session=session) as client:
            await client.authenticate()
            await client.renew_token()
            assert client.token == "renewed"


class TestCodes:
    async def test_manage_code(self):
        session = _make_session(_auth_response(), _ok())
        async with InimCloud("user@test.com", "pass", session=session) as client:
            await client.manage_code(42, 1, Name="User1")

        assert session.calls[1]["method"] == "ManageCode"
        assert session.calls[1]["params"]["CodeIndex"] == 1
        assert session.calls[1]["params"]["Name"] == "User1"

    async def test_get_default_pin(self):
        session = _make_session(_auth_response(), _ok({"Pin": "0000"}))
        async with InimCloud("user@test.com", "pass", session=session) as client:
            result = await client.get_default_pin(42)
            assert result["Pin"] == "0000"

    async def test_set_pin(self):
        session = _make_session(_auth_response(), _ok())
        async with InimCloud("user@test.com", "pass", session=session) as client:
            await client.set_pin(42, "1234")

        assert session.calls[1]["method"] == "SetPin"
        assert session.calls[1]["params"]["Pin"] == "1234"


class TestThermostat:
    async def test_get_thermostat_presets(self):
        session = _make_session(_auth_response(), _ok({"Presets": []}))
        async with InimCloud("user@test.com", "pass", session=session) as client:
            result = await client.get_thermostat_presets(42)
            assert "Presets" in result

    async def test_set_thermostat(self):
        session = _make_session(_auth_response(), _ok())
        async with InimCloud("user@test.com", "pass", session=session) as client:
            await client.set_thermostat(42, 1, Temperature=22.5)

        params = session.calls[1]["params"]
        assert params["ThermostatId"] == 1
        assert params["Temperature"] == 22.5

    async def test_set_thermostat_preset(self):
        session = _make_session(_auth_response(), _ok())
        async with InimCloud("user@test.com", "pass", session=session) as client:
            await client.set_thermostat_preset(42, 1, 3)

        params = session.calls[1]["params"]
        assert params["PresetId"] == 3


class TestConfiguration:
    async def test_get_configuration(self):
        session = _make_session(_auth_response(), _ok({"Config": {}}))
        async with InimCloud("user@test.com", "pass", session=session) as client:
            result = await client.get_configuration(42)
            assert "Config" in result

    async def test_save_configuration(self):
        session = _make_session(_auth_response(), _ok())
        async with InimCloud("user@test.com", "pass", session=session) as client:
            await client.save_configuration(42, {"Key": "Value"})

        assert session.calls[1]["method"] == "SaveConfiguration"

    async def test_set_device_order(self):
        session = _make_session(_auth_response(), _ok())
        async with InimCloud("user@test.com", "pass", session=session) as client:
            await client.set_device_order([42, 43, 44])

        assert session.calls[1]["method"] == "SetDeviceOrder"
        assert session.calls[1]["params"]["DeviceIds"] == [42, 43, 44]

    async def test_get_sound_prefs(self):
        session = _make_session(_auth_response(), _ok({"Prefs": []}))
        async with InimCloud("user@test.com", "pass", session=session) as client:
            result = await client.get_sound_prefs(42)
            assert "Prefs" in result


class TestBind:
    async def test_get_bind_requests(self):
        session = _make_session(_auth_response(), _ok({"Requests": []}))
        async with InimCloud("user@test.com", "pass", session=session) as client:
            result = await client.get_bind_requests()
            assert "Requests" in result

    async def test_bind_user_begin(self):
        session = _make_session(_auth_response(), _ok())
        async with InimCloud("user@test.com", "pass", session=session) as client:
            await client.bind_user_begin(42, 7)

        assert session.calls[1]["method"] == "BindUserBegin"

    async def test_bind_user_complete(self):
        session = _make_session(_auth_response(), _ok())
        async with InimCloud("user@test.com", "pass", session=session) as client:
            await client.bind_user_complete(42, 7, Code="1234")

        assert session.calls[1]["method"] == "BindUserComplete"


class TestDocuments:
    async def test_get_documents(self):
        session = _make_session(_auth_response(), _ok({"Docs": []}))
        async with InimCloud("user@test.com", "pass", session=session) as client:
            result = await client.get_documents(42)
            assert "Docs" in result

    async def test_accept_documents(self):
        session = _make_session(_auth_response(), _ok())
        async with InimCloud("user@test.com", "pass", session=session) as client:
            await client.accept_documents(42, [1, 2])

        assert session.calls[1]["method"] == "AcceptDocuments"
        assert session.calls[1]["params"]["DocumentIds"] == [1, 2]


class TestObjectContainers:
    async def test_set_object_container(self):
        session = _make_session(_auth_response(), _ok())
        async with InimCloud("user@test.com", "pass", session=session) as client:
            await client.set_object_container(42, {"Name": "Living Room"})

        assert session.calls[1]["method"] == "SetObjectContainer"

    async def test_set_object_order(self):
        session = _make_session(_auth_response(), _ok())
        async with InimCloud("user@test.com", "pass", session=session) as client:
            await client.set_object_order(42, [1, 2, 3])

        assert session.calls[1]["method"] == "SetObjectOrder"

    async def test_delete_object_container(self):
        session = _make_session(_auth_response(), _ok())
        async with InimCloud("user@test.com", "pass", session=session) as client:
            await client.delete_object_container(42, 7)

        assert session.calls[1]["method"] == "DeleteObjectContainer"


class TestAvatar:
    async def test_set_image(self):
        session = _make_session(_auth_response(), _ok())
        async with InimCloud("user@test.com", "pass", session=session) as client:
            await client.set_image(42, "base64data", ZoneId=5)

        assert session.calls[1]["method"] == "SetImage"
        assert session.calls[1]["params"]["ImageData"] == "base64data"

    async def test_delete_avatar(self):
        session = _make_session(_auth_response(), _ok())
        async with InimCloud("user@test.com", "pass", session=session) as client:
            await client.delete_avatar(42)

        assert session.calls[1]["method"] == "DeleteAvatar"


class TestPush:
    async def test_push_token(self):
        session = _make_session(_auth_response(), _ok())
        async with InimCloud("user@test.com", "pass", session=session) as client:
            await client.push_token("fcm-token-abc")

        assert session.calls[1]["method"] == "PushToken"
        assert session.calls[1]["params"]["Token"] == "fcm-token-abc"


class TestNvr:
    async def test_save_file(self):
        session = _make_session(_auth_response(), _ok())
        async with InimCloud("user@test.com", "pass", session=session) as client:
            await client.save_file(42, {"Name": "snap.jpg"})

        assert session.calls[1]["method"] == "SaveFile"

    async def test_delete_file(self):
        session = _make_session(_auth_response(), _ok())
        async with InimCloud("user@test.com", "pass", session=session) as client:
            await client.delete_file(42, 99)

        assert session.calls[1]["method"] == "DeleteFile"
        assert session.calls[1]["params"]["FileId"] == 99


class TestServiceRequest:
    async def test_accept_service_request(self):
        session = _make_session(_auth_response(), _ok())
        async with InimCloud("user@test.com", "pass", session=session) as client:
            await client.accept_service_request(123)

        assert session.calls[1]["method"] == "AcceptServiceRequest"


class TestErrorHandling:
    async def test_api_error_raises(self):
        session = _make_session(_auth_response(), _err(99, "Something wrong"))
        async with InimCloud("user@test.com", "pass", session=session) as client:
            with pytest.raises(InimCloudError, match="Something wrong") as exc_info:
                await client.get_devices()
            assert exc_info.value.code == 99

    async def test_rate_limit_http_429(self):
        session = _FakeSession([_auth_response(), _FakeResp({}, status=429)])
        async with InimCloud("user@test.com", "pass", session=session) as client:
            with pytest.raises(InimRateLimitError):
                await client.get_devices()

    async def test_rate_limit_quota_message(self):
        session = _make_session(_auth_response(), _err(50, "quota exceeded"))
        async with InimCloud("user@test.com", "pass", session=session) as client:
            with pytest.raises(InimRateLimitError):
                await client.get_devices()

    async def test_auto_reauth_on_token_expiry(self):
        session = _make_session(
            _auth_response("tok1"),
            _err(19, "expired"),
            _auth_response("tok2"),
            _devices_response(),
        )
        async with InimCloud("user@test.com", "pass", session=session) as client:
            devices = await client.get_devices()
            assert len(devices) == 1
            assert client.token == "tok2"

    async def test_all_auth_error_codes(self):
        for code in [18, 19, 20, 27]:
            session = _make_session(_err(code, "auth fail"))
            async with InimCloud("user@test.com", "pass", session=session) as client:
                client._token = "existing-token"
                with pytest.raises(InimAuthError):
                    await client._request("Test")


class TestContextManager:
    async def test_context_manager(self):
        session = _FakeSession([])
        async with InimCloud("user", "pass", session=session) as client:
            pass

    async def test_close_idempotent(self):
        client = InimCloud("user", "pass")
        await client.close()
        await client.close()

    async def test_owns_session_cleanup(self):
        client = InimCloud("user", "pass")
        assert client._owns_session is True
        await client.close()


class TestWebSocketParsing:
    def test_parse_event(self):
        msg = json.dumps({
            "Type": "EVENT",
            "Data": {
                "Data": json.dumps({
                    "ZoneList": [{"Id": 1, "Status": 2}],
                    "AreaList": [{"Id": 1, "Armed": 1}],
                }),
            },
        })
        result = InimCloud._parse_ws(msg)
        assert result is not None
        assert result["ZoneList"][0]["Status"] == 2
        assert result["AreaList"][0]["Armed"] == 1

    def test_parse_non_event(self):
        msg = json.dumps({"Type": "PING", "Data": {}})
        assert InimCloud._parse_ws(msg) is None

    def test_parse_invalid_json(self):
        assert InimCloud._parse_ws("not json") is None

    def test_parse_empty(self):
        assert InimCloud._parse_ws("") is None
        assert InimCloud._parse_ws("   ") is None

    def test_parse_keepalive(self):
        assert InimCloud._parse_ws("@ ") is None

    def test_parse_event_with_invalid_inner(self):
        msg = json.dumps({
            "Type": "EVENT",
            "Data": {"Data": "not valid json"},
        })
        assert InimCloud._parse_ws(msg) is None

    def test_parse_event_with_no_inner_data(self):
        msg = json.dumps({
            "Type": "EVENT",
            "Data": {},
        })
        assert InimCloud._parse_ws(msg) is None
