"""Command-line interface for the INIM Cloud client."""

from __future__ import annotations

import argparse
import asyncio
import getpass
import json
import os
import sys
from typing import Any

from inim_cloud.client import InimCloud, InimCloudError


def _get_client(args: argparse.Namespace) -> InimCloud:
    username = args.username or os.environ.get("INIM_USERNAME", "")
    password = args.password or os.environ.get("INIM_PASSWORD", "")
    if not username:
        username = input("INIM Cloud username: ")
    if not password:
        password = getpass.getpass("INIM Cloud password: ")
    if not username or not password:
        print("Error: username and password required", file=sys.stderr)
        sys.exit(1)
    return InimCloud(username, password)


def _get_code(args: argparse.Namespace) -> str:
    code = getattr(args, "code", None) or os.environ.get("INIM_CODE", "")
    if not code:
        code = getpass.getpass("Panel code: ")
    if not code:
        print("Error: panel code required (--code, INIM_CODE, or prompt)", file=sys.stderr)
        sys.exit(1)
    return code


def _dump(data: Any) -> None:
    print(json.dumps(data, indent=2, ensure_ascii=False, default=str))


async def _cmd_status(client: InimCloud, args: argparse.Namespace) -> None:
    devices = await client.get_devices()
    if not devices:
        print("No devices found.")
        return
    for dev in devices:
        panel = dev.get("Panel", dev)
        print(f"Device: {panel.get('Name', '?')} (ID {panel.get('DeviceId', '?')})")
        print(f"  Model: {panel.get('ModelFamily', '?')} #{panel.get('ModelNumber', '')}")
        print(f"  Serial: {panel.get('SerialNumber', '?')}")
        print(f"  FW: {panel.get('FirmwareVersionMajor', '?')}.{panel.get('FirmwareVersionMinor', '?')}")
        print(f"  Network: {'Online' if panel.get('NetworkStatus') == 1 else 'Offline'}")
        active = panel.get("ActiveScenario")
        if active is not None:
            print(f"  Active scenario: {active}")

        areas = panel.get("Areas", [])
        if areas:
            print(f"  Areas ({len(areas)}):")
            for a in areas:
                armed = "ARMED" if a.get("Armed") == 1 else "DISARMED"
                alarm = " ALARM!" if a.get("Alarm") else ""
                print(f"    [{a.get('Id', '?')}] {a.get('Name', '?')}: {armed}{alarm}")

        zones = panel.get("Zones", [])
        open_zones = [z for z in zones if z.get("Status") == 2]
        if open_zones:
            print(f"  Open zones ({len(open_zones)}/{len(zones)}):")
            for z in open_zones:
                print(f"    [{z.get('Id', '?')}] {z.get('Name', '?')}")
        else:
            print(f"  All {len(zones)} zones closed")


async def _cmd_devices(client: InimCloud, args: argparse.Namespace) -> None:
    devices = await client.get_devices()
    if args.json:
        _dump(devices)
    else:
        for dev in devices:
            panel = dev.get("Panel", dev)
            print(f"[{panel.get('DeviceId', '?')}] {panel.get('Name', '?')}"
                  f" — {panel.get('ModelFamily', '?')}"
                  f" S/N {panel.get('SerialNumber', '?')}")


async def _cmd_arm(client: InimCloud, args: argparse.Namespace) -> None:
    if args.areas:
        code = _get_code(args)
        result = await client.arm_areas(args.device_id, args.areas, code)
    else:
        result = await client.arm(args.device_id, args.scenario)
    _dump(result)


async def _cmd_disarm(client: InimCloud, args: argparse.Namespace) -> None:
    if args.areas:
        code = _get_code(args)
        result = await client.disarm_areas(args.device_id, args.areas, code)
    else:
        result = await client.disarm(args.device_id, args.scenario)
    _dump(result)


async def _cmd_scenario(client: InimCloud, args: argparse.Namespace) -> None:
    result = await client.activate_scenario(args.device_id, args.scenario_id)
    _dump(result)


async def _cmd_bypass(client: InimCloud, args: argparse.Namespace) -> None:
    code = _get_code(args)
    result = await client.bypass_zone(args.device_id, args.zone_id, code)
    _dump(result)


async def _cmd_reinstate(client: InimCloud, args: argparse.Namespace) -> None:
    code = _get_code(args)
    result = await client.reinstate_zone(args.device_id, args.zone_id, code)
    _dump(result)


async def _cmd_output_on(client: InimCloud, args: argparse.Namespace) -> None:
    code = _get_code(args)
    result = await client.output_on(args.device_id, args.zone_id, code)
    _dump(result)


async def _cmd_output_off(client: InimCloud, args: argparse.Namespace) -> None:
    code = _get_code(args)
    result = await client.output_off(args.device_id, args.zone_id, code)
    _dump(result)


async def _cmd_events(client: InimCloud, args: argparse.Namespace) -> None:
    result = await client.get_device_events(
        args.device_id,
        start_date=args.start_date,
        end_date=args.end_date,
    )
    _dump(result)


async def _cmd_logs(client: InimCloud, args: argparse.Namespace) -> None:
    result = await client.read_log_entries(args.device_id)
    _dump(result)


async def _cmd_poll(client: InimCloud, args: argparse.Namespace) -> None:
    result = await client.request_poll(args.device_id)
    _dump(result)


async def _cmd_user(client: InimCloud, args: argparse.Namespace) -> None:
    result = await client.get_user_info()
    _dump(result)


async def _cmd_config(client: InimCloud, args: argparse.Namespace) -> None:
    result = await client.get_configuration(args.device_id)
    _dump(result)


async def _cmd_thermostat(client: InimCloud, args: argparse.Namespace) -> None:
    result = await client.get_thermostat_presets(args.device_id)
    _dump(result)


async def _cmd_watch(client: InimCloud, args: argparse.Namespace) -> None:
    print("Connecting to WebSocket (Ctrl+C to stop)…")
    try:
        async for event in client.events(reconnect=True):
            _dump(event)
            print("---")
    except KeyboardInterrupt:
        pass


async def _cmd_raw(client: InimCloud, args: argparse.Namespace) -> None:
    params = {}
    if args.params:
        params = json.loads(args.params)
    result = await client._authed_request(args.method, params)
    _dump(result)


async def _run(args: argparse.Namespace) -> None:
    client = _get_client(args)
    async with client:
        handler = getattr(args, "func", None)
        if handler:
            await handler(client, args)
        else:
            print("No command specified. Use --help.", file=sys.stderr)
            sys.exit(1)


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="inim-cloud",
        description="INIM Cloud command-line client",
    )
    p.add_argument("-u", "--username", help="INIM Cloud username (or INIM_USERNAME)")
    p.add_argument("-p", "--password", help="INIM Cloud password (or INIM_PASSWORD)")
    p.add_argument("--json", action="store_true", help="Force JSON output")

    sub = p.add_subparsers(dest="command")

    # status
    s = sub.add_parser("status", help="Show panel status overview")
    s.set_defaults(func=_cmd_status)

    # devices
    s = sub.add_parser("devices", help="List all devices")
    s.set_defaults(func=_cmd_devices)

    # arm
    s = sub.add_parser("arm", help="Arm the panel")
    s.add_argument("device_id", type=int)
    s.add_argument("--scenario", type=int, default=0)
    s.add_argument("--areas", type=int, nargs="+")
    s.add_argument("--code", help="Panel code (required for per-area)")
    s.set_defaults(func=_cmd_arm)

    # disarm
    s = sub.add_parser("disarm", help="Disarm the panel")
    s.add_argument("device_id", type=int)
    s.add_argument("--scenario", type=int, default=1)
    s.add_argument("--areas", type=int, nargs="+")
    s.add_argument("--code", help="Panel code (required for per-area)")
    s.set_defaults(func=_cmd_disarm)

    # scenario
    s = sub.add_parser("scenario", help="Activate a scenario")
    s.add_argument("device_id", type=int)
    s.add_argument("scenario_id", type=int)
    s.set_defaults(func=_cmd_scenario)

    # bypass
    s = sub.add_parser("bypass", help="Bypass a zone")
    s.add_argument("device_id", type=int)
    s.add_argument("zone_id", type=int)
    s.add_argument("--code", help="Panel code (or INIM_CODE env var)")
    s.set_defaults(func=_cmd_bypass)

    # reinstate
    s = sub.add_parser("reinstate", help="Reinstate a bypassed zone")
    s.add_argument("device_id", type=int)
    s.add_argument("zone_id", type=int)
    s.add_argument("--code", help="Panel code (or INIM_CODE env var)")
    s.set_defaults(func=_cmd_reinstate)

    # output-on
    s = sub.add_parser("output-on", help="Turn output ON")
    s.add_argument("device_id", type=int)
    s.add_argument("zone_id", type=int)
    s.add_argument("--code", help="Panel code (or INIM_CODE env var)")
    s.set_defaults(func=_cmd_output_on)

    # output-off
    s = sub.add_parser("output-off", help="Turn output OFF")
    s.add_argument("device_id", type=int)
    s.add_argument("zone_id", type=int)
    s.add_argument("--code", help="Panel code (or INIM_CODE env var)")
    s.set_defaults(func=_cmd_output_off)

    # events
    s = sub.add_parser("events", help="Get device events")
    s.add_argument("device_id", type=int)
    s.add_argument("--start-date")
    s.add_argument("--end-date")
    s.set_defaults(func=_cmd_events)

    # logs
    s = sub.add_parser("logs", help="Read panel log entries")
    s.add_argument("device_id", type=int)
    s.set_defaults(func=_cmd_logs)

    # poll
    s = sub.add_parser("poll", help="Request a poll from the panel")
    s.add_argument("device_id", type=int)
    s.set_defaults(func=_cmd_poll)

    # user
    s = sub.add_parser("user", help="Get current user info")
    s.set_defaults(func=_cmd_user)

    # config
    s = sub.add_parser("config", help="Get device configuration")
    s.add_argument("device_id", type=int)
    s.set_defaults(func=_cmd_config)

    # thermostat
    s = sub.add_parser("thermostat", help="Get thermostat presets")
    s.add_argument("device_id", type=int)
    s.set_defaults(func=_cmd_thermostat)

    # watch
    s = sub.add_parser("watch", help="Watch real-time WebSocket events")
    s.set_defaults(func=_cmd_watch)

    # raw
    s = sub.add_parser("raw", help="Send a raw API method")
    s.add_argument("method", help="API method name (e.g. GetSoundPrefs)")
    s.add_argument("--params", help="JSON params string")
    s.set_defaults(func=_cmd_raw)

    return p


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()
    if not args.command:
        parser.print_help()
        sys.exit(1)
    try:
        asyncio.run(_run(args))
    except InimCloudError as exc:
        print(f"Error: {exc} (code {exc.code})", file=sys.stderr)
        sys.exit(1)
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
