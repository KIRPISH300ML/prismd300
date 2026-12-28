#!/usr/bin/env python3
"""Fast stdlib-only CLI client (rgbd-ctl) for controlling rgbd over Unix socket."""

from __future__ import annotations

import argparse
import json
import os
import socket
import sys
import tomllib
from pathlib import Path
from typing import Any


def _expand_path(raw: str) -> Path:
    return Path(os.path.expandvars(os.path.expanduser(raw)))


def _default_config_path() -> Path:
    xdg_config = os.environ.get("XDG_CONFIG_HOME")
    base = Path(xdg_config) if xdg_config else Path.home() / ".config"
    return base / "rgbd" / "config.toml"


def _resolve_socket_path(cli_socket: str | None, config_path: Path | None) -> Path:
    if cli_socket:
        return _expand_path(cli_socket)

    cfg = config_path or _default_config_path()
    if cfg.is_file():
        try:
            with cfg.open("rb") as fh:
                data = tomllib.load(fh)
            configured = data.get("daemon", {}).get("socket_path", "")
            if configured:
                return _expand_path(str(configured))
        except (OSError, tomllib.TOMLDecodeError):
            pass

    runtime_dir = os.environ.get("XDG_RUNTIME_DIR")
    if runtime_dir:
        return Path(runtime_dir) / "rgbd.sock"
    return Path(f"/tmp/rgbd-{os.getuid()}.sock")


def _send_command(socket_path: Path, payload: dict[str, Any], timeout: float) -> dict[str, Any]:
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
        sock.settimeout(timeout)
        sock.connect(str(socket_path))
        sock.sendall((json.dumps(payload) + "\n").encode("utf-8"))
        chunks: list[bytes] = []
        while True:
            chunk = sock.recv(4096)
            if not chunk:
                break
            chunks.append(chunk)
            if b"\n" in chunk:
                break
    raw = b"".join(chunks).decode("utf-8").strip()
    return json.loads(raw) if raw else {"ok": False, "error": "Empty response from daemon"}


def _format_status(data: dict[str, Any]) -> str:
    palette = data.get("palette", {})
    devices = data.get("devices", [])
    backend_state = "dry-run" if data.get("dry_run") else ("connected" if data.get("connected") else "disconnected")
    lines = [
        f"Mode:       {data.get('mode')} (available: {', '.join(data.get('available_modes', []))})",
        f"Brightness: {data.get('brightness')}%",
        f"Sync:       {'on' if data.get('sync') else 'off'} (source: {palette.get('source', 'unknown')})",
        f"Palette:    primary={palette.get('primary')} secondary={palette.get('secondary')} accent={palette.get('accent')}",
        f"Backend:    {backend_state} ({len(devices)} device(s))",
    ]
    for dev in devices:
        state_str = "on" if dev.get("enabled", True) else "OFF"
        overrides: list[str] = []
        if dev.get("override_mode"):
            overrides.append(f"mode={dev['override_mode']}")
        if dev.get("override_brightness") is not None:
            overrides.append(f"brightness={dev['override_brightness']}%")
        if dev.get("override_color"):
            overrides.append(f"color={dev['override_color']}")
        if dev.get("color_order") and dev.get("color_order") != "rgb":
            overrides.append(f"order={dev['color_order']}")
        ov_str = f" [{', '.join(overrides)}]" if overrides else ""
        lines.append(
            f"  [{dev.get('index')}] {dev.get('display_name', dev.get('name'))} "
            f"({dev.get('leds')} LEDs, {state_str}, id={dev.get('id')}){ov_str}"
        )
    return "\n".join(lines)


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="rgbd-ctl", description="Control the rgbd ARGB daemon")
    parser.add_argument("--socket", default=None, help="Override Unix socket path")
    parser.add_argument("--config", type=Path, default=None, help="Path to config.toml")
    parser.add_argument("--timeout", type=float, default=2.0, help="Socket timeout in seconds")

    sub = parser.add_subparsers(dest="command", required=True)

    p_status = sub.add_parser("status", help="Show daemon status")
    p_status.add_argument("--json", action="store_true", dest="as_json", help="Print raw JSON")

    p_mode = sub.add_parser("mode", help="Set active lighting effect")
    p_mode.add_argument("name", help="Effect name (e.g. static_theme, breathing, rainbow)")

    p_bright = sub.add_parser("brightness", help="Set brightness (0-100)")
    p_bright.add_argument("value", type=int, help="Brightness percentage 0..100")

    p_color = sub.add_parser("color", help="Set custom palette colors (#RRGGBB)")
    p_color.add_argument("primary", nargs="?", default=None, help="Primary hex color (#RRGGBB)")
    p_color.add_argument("--secondary", default=None, help="Optional secondary hex color (#RRGGBB)")
    p_color.add_argument("--accent", default=None, help="Optional accent hex color (#RRGGBB)")
    p_color.add_argument(
        "--keep-sync",
        action="store_true",
        help="Keep matugen sync enabled instead of switching to custom color immediately",
    )

    p_param = sub.add_parser("param", help="Configure per-effect numeric parameters")
    p_param.add_argument("effect", help="Effect name (e.g. breathing, comet, audio)")
    p_param.add_argument("key", help="Parameter name (e.g. speed, tail, sensitivity) or 'reset'")
    p_param.add_argument("value", nargs="?", type=float, default=None, help="Numeric value")

    p_dev = sub.add_parser("device", help="Enable, disable, or override a single device")
    p_dev.add_argument("target", help="Device index (e.g. 0) or id (e.g. ene_dram:0)")
    p_dev.add_argument(
        "action",
        choices=["enable", "disable", "toggle", "brightness", "mode", "color", "order", "reset"],
        help="Action to apply to the device",
    )
    p_dev.add_argument(
        "value",
        nargs="?",
        default=None,
        help="Value for brightness (0-100|inherit), mode (<name>|inherit), color (#RRGGBB|inherit), or order (rgb|grb|...)",
    )

    p_sync = sub.add_parser("sync", help="Control matugen palette synchronization")
    p_sync.add_argument("action", nargs="?", default="toggle", choices=["toggle", "on", "off"])

    p_role = sub.add_parser("role", help="Select which matugen theme color role to use")
    p_role.add_argument("name", choices=["primary", "secondary", "accent", "highlight"])

    sub.add_parser("reload", help="Reload matugen palette immediately")
    sub.add_parser("quit", help="Stop the daemon cleanly")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    socket_path = _resolve_socket_path(args.socket, args.config)

    if args.command == "status":
        payload: dict[str, Any] = {"cmd": "status"}
    elif args.command == "mode":
        payload = {"cmd": "mode", "value": args.name}
    elif args.command == "brightness":
        payload = {"cmd": "brightness", "value": args.value}
    elif args.command == "color":
        payload = {
            "cmd": "color",
            "disable_sync": not args.keep_sync,
        }
        if args.primary is not None:
            payload["primary"] = args.primary
        if args.secondary is not None:
            payload["secondary"] = args.secondary
        if args.accent is not None:
            payload["accent"] = args.accent
    elif args.command == "param":
        payload = {
            "cmd": "effect_param",
            "effect": args.effect,
            "key": args.key,
            "value": args.value,
        }
    elif args.command == "device":
        payload = {
            "cmd": "device",
            "target": args.target,
            "action": args.action,
            "value": args.value,
        }
    elif args.command == "sync":
        payload = {"cmd": "sync", "value": args.action}
    elif args.command == "role":
        payload = {"cmd": "role", "value": args.name}
    elif args.command == "reload":
        payload = {"cmd": "reload"}
    elif args.command == "quit":
        payload = {"cmd": "quit"}
    else:
        parser.error(f"Unknown command: {args.command}")
        return 2

    try:
        response = _send_command(socket_path, payload, args.timeout)
    except (FileNotFoundError, ConnectionRefusedError):
        print(f"rgbd is not running (socket: {socket_path})", file=sys.stderr)
        return 1
    except OSError as exc:
        print(f"Socket error ({socket_path}): {exc}", file=sys.stderr)
        return 1

    if not response.get("ok"):
        print(f"Error: {response.get('error', 'unknown error')}", file=sys.stderr)
        return 1

    if args.command == "status":
        if args.as_json:
            print(json.dumps(response, indent=2))
        else:
            print(_format_status(response))
    elif args.command == "quit":
        print("rgbd stopping...")
    else:
        palette = response.get("palette", {})
        print(
            f"ok: mode={response.get('mode')} brightness={response.get('brightness')}% "
            f"sync={'on' if response.get('sync') else 'off'} color={palette.get('primary')}"
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
