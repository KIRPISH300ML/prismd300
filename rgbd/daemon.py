"""Asyncio ARGB daemon with Unix socket control, per-device overrides, and OpenRGB worker."""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import signal
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from rgbd.config import AppConfig, default_config_path, load_config
from rgbd.effects import EFFECT_REGISTRY, get_effect, list_effect_names
from rgbd.effects.base import Effect, EffectContext
from rgbd.palette import (
    VALID_ROLES,
    Palette,
    PaletteManager,
    is_valid_hex_color,
    normalize_hex_color,
    parse_hex_color,
    rgb_to_hex,
)
from rgbd.rgb_backend import (
    VALID_COLOR_ORDERS,
    BaseRGBBackend,
    DeviceSummary,
    DryRunBackend,
    OpenRGBBackend,
)

logger = logging.getLogger("rgbd")


@dataclass(slots=True)
class DeviceOverride:
    """Optional per-device overrides; None means inherit global daemon setting."""

    enabled: bool = True
    mode: str | None = None
    brightness: int | None = None
    color: str | None = None
    color_order: str | None = None

    def is_default(self) -> bool:
        return (
            self.enabled
            and self.mode is None
            and self.brightness is None
            and self.color is None
            and self.color_order is None
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "enabled": self.enabled,
            "mode": self.mode,
            "brightness": self.brightness,
            "color": self.color,
            "color_order": self.color_order,
        }


class RGBDaemon:
    """Main daemon coordinating Unix-socket IPC, palette state, effects, and RGB backend."""

    def __init__(self, config: AppConfig, *, dry_run: bool = False) -> None:
        self._config = config
        self._dry_run = dry_run
        self._socket_path: Path = config.daemon.resolved_socket_path()
        self._state_path: Path = config.palette.resolved_path().parent / "state.json"
        self._palette_mgr = PaletteManager(config.palette)
        self._backend: BaseRGBBackend = (
            DryRunBackend(config.openrgb) if dry_run else OpenRGBBackend(config.openrgb)
        )
        self._worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix="openrgb-worker")

        self._effects_cache: dict[str, Effect] = {name: cls() for name, cls in EFFECT_REGISTRY.items()}
        self._brightness: int = config.daemon.default_brightness
        self._sync_matugen: bool = config.daemon.sync_matugen
        self._theme_role: str = "primary"
        self._effect: Effect = self._resolve_initial_effect(config.daemon.default_mode)
        self._device_overrides: dict[str, DeviceOverride] = {}

        self._dirty: bool = True
        self._start_time: float = time.monotonic()
        self._stop_event = asyncio.Event()
        self._server: asyncio.AbstractServer | None = None
        self._load_state()

    def _resolve_initial_effect(self, name: str) -> Effect:
        if name in self._effects_cache:
            return self._effects_cache[name]
        logger.warning("Configured default_mode '%s' unknown; falling back to static_theme", name)
        return self._effects_cache["static_theme"]

    def _load_state(self) -> None:
        if self._dry_run or not self._state_path.is_file():
            return
        try:
            raw = json.loads(self._state_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            logger.warning("Ignoring corrupt state file %s: %s", self._state_path, exc)
            return
        if not isinstance(raw, dict):
            return

        if isinstance(mode := raw.get("mode"), str) and mode in self._effects_cache:
            self._effect = self._effects_cache[mode]
        if isinstance(bright := raw.get("brightness"), int) and 0 <= bright <= 100:
            self._brightness = bright
        if isinstance(sync := raw.get("sync"), bool):
            self._sync_matugen = sync
        if isinstance(role := raw.get("theme_role"), str) and role in VALID_ROLES:
            self._theme_role = role

        custom = raw.get("custom_palette")
        if isinstance(custom, dict):
            p = custom.get("primary")
            s = custom.get("secondary")
            a = custom.get("accent")
            if is_valid_hex_color(p) or is_valid_hex_color(s) or is_valid_hex_color(a):
                self._palette_mgr.set_custom_colors(
                    primary=normalize_hex_color(p) if is_valid_hex_color(p) else None,
                    secondary=normalize_hex_color(s) if is_valid_hex_color(s) else None,
                    accent=normalize_hex_color(a) if is_valid_hex_color(a) else None,
                )

        raw_params = raw.get("effect_params")
        if isinstance(raw_params, dict):
            for eff_name, params in raw_params.items():
                if eff_name in self._effects_cache and isinstance(params, dict):
                    merged = dict(self._config.effects.get(eff_name, {}))
                    for k, v in params.items():
                        if isinstance(v, (int, float)):
                            merged[str(k)] = float(v)
                    self._config.effects[eff_name] = merged

        raw_devs = raw.get("devices")
        if isinstance(raw_devs, dict):
            for dev_id, entry in raw_devs.items():
                if not isinstance(entry, dict):
                    continue
                ov = DeviceOverride(
                    enabled=bool(entry.get("enabled", True)),
                    mode=entry["mode"] if entry.get("mode") in self._effects_cache else None,
                    brightness=(
                        entry["brightness"]
                        if isinstance(entry.get("brightness"), int) and 0 <= entry["brightness"] <= 100
                        else None
                    ),
                    color=(
                        normalize_hex_color(entry["color"])
                        if is_valid_hex_color(entry.get("color"))
                        else None
                    ),
                    color_order=(
                        entry["color_order"]
                        if entry.get("color_order") in VALID_COLOR_ORDERS and entry.get("color_order") != "rgb"
                        else None
                    ),
                )
                if not ov.is_default():
                    self._device_overrides[str(dev_id)] = ov

    def _save_state(self) -> None:
        if self._dry_run:
            return
        custom = self._palette_mgr.custom_palette
        payload: dict[str, Any] = {
            "mode": self._effect.name,
            "brightness": self._brightness,
            "sync": self._sync_matugen,
            "theme_role": self._theme_role,
            "custom_palette": (
                {
                    "primary": rgb_to_hex(custom.primary),
                    "secondary": rgb_to_hex(custom.secondary),
                    "accent": rgb_to_hex(custom.accent),
                }
                if custom is not None
                else None
            ),
            "effect_params": self._config.effects,
            "devices": {
                dev_id: ov.to_dict()
                for dev_id, ov in self._device_overrides.items()
                if not ov.is_default()
            },
        }
        try:
            self._state_path.parent.mkdir(parents=True, exist_ok=True)
            tmp_path = self._state_path.with_suffix(".tmp")
            tmp_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
            tmp_path.replace(self._state_path)
        except OSError as exc:
            logger.warning("Failed to persist state to %s: %s", self._state_path, exc)

    def _resolve_device(self, target: Any) -> DeviceSummary | None:
        summaries = self._backend.device_summaries()
        key = str(target).strip()
        if key.isdigit():
            idx = int(key)
            if 0 <= idx < len(summaries):
                return summaries[idx]
        for dev in summaries:
            if dev.id == key or dev.display_name.lower() == key.lower():
                return dev
        return None

    def _device_status_list(self, global_palette: Palette) -> list[dict[str, Any]]:
        result: list[dict[str, Any]] = []
        for dev in self._backend.device_summaries():
            ov = self._device_overrides.get(dev.id)
            enabled = ov.enabled if ov else True
            ov_mode = ov.mode if ov else None
            ov_brightness = ov.brightness if ov else None
            ov_color = ov.color if ov else None
            ov_order = ov.color_order if ov else None

            eff_mode = ov_mode or self._effect.name
            eff_brightness = 0 if not enabled else (ov_brightness if ov_brightness is not None else self._brightness)
            eff_color = ov_color or rgb_to_hex(global_palette.primary)
            eff_order = ov_order or "rgb"

            entry = dev.to_dict()
            entry.update(
                {
                    "enabled": enabled,
                    "override_mode": ov_mode,
                    "override_brightness": ov_brightness,
                    "override_color": ov_color,
                    "color_order": eff_order,
                    "effective_mode": eff_mode,
                    "effective_brightness": eff_brightness,
                    "effective_color": eff_color,
                }
            )
            result.append(entry)
        return result

    def _status_payload(self) -> dict[str, Any]:
        palette = self._palette_mgr.active_palette(self._sync_matugen, self._theme_role)
        custom = self._palette_mgr.custom_palette
        matugen_pal = self._palette_mgr.matugen_palette
        return {
            "ok": True,
            "mode": self._effect.name,
            "available_modes": list_effect_names(),
            "brightness": self._brightness,
            "sync": self._sync_matugen,
            "theme_role": self._theme_role,
            "dry_run": self._dry_run,
            "connected": self._backend.is_connected,
            "devices": self._device_status_list(palette),
            "palette": palette.to_dict(),
            "matugen_palette": matugen_pal.to_dict() if matugen_pal is not None else None,
            "custom_palette": (
                {
                    "primary": rgb_to_hex(custom.primary),
                    "secondary": rgb_to_hex(custom.secondary),
                    "accent": rgb_to_hex(custom.accent),
                }
                if custom is not None
                else None
            ),
            "effect_params": self._config.effects,
            "palette_path": str(self._palette_mgr.path),
            "socket_path": str(self._socket_path),
        }

    def _handle_device_command(self, request: dict[str, Any]) -> dict[str, Any]:
        dev = self._resolve_device(request.get("target", ""))
        if dev is None:
            return {"ok": False, "error": f"Unknown device '{request.get('target')}'"}

        action = str(request.get("action", "")).strip().lower()
        ov = self._device_overrides.setdefault(dev.id, DeviceOverride())

        if action == "enable":
            ov.enabled = True
        elif action == "disable":
            ov.enabled = False
        elif action == "toggle":
            ov.enabled = not ov.enabled
        elif action == "reset":
            self._device_overrides.pop(dev.id, None)
        elif action == "brightness":
            raw = request.get("value")
            if raw is None or str(raw).lower() in ("inherit", "global", "auto", ""):
                ov.brightness = None
            else:
                try:
                    val = int(raw)
                except (TypeError, ValueError):
                    return {"ok": False, "error": "Device brightness must be 0..100 or 'inherit'"}
                if not 0 <= val <= 100:
                    return {"ok": False, "error": "Device brightness must be between 0 and 100"}
                ov.brightness = val
        elif action == "mode":
            raw = str(request.get("value", "")).strip()
            if raw.lower() in ("inherit", "global", "auto", ""):
                ov.mode = None
            elif raw in self._effects_cache:
                ov.mode = raw
            else:
                available = ", ".join(sorted(self._effects_cache))
                return {"ok": False, "error": f"Unknown effect '{raw}'. Available: {available}"}
        elif action == "color":
            raw = str(request.get("value", "")).strip()
            if raw.lower() in ("inherit", "global", "auto", ""):
                ov.color = None
            elif is_valid_hex_color(raw):
                ov.color = normalize_hex_color(raw)
            else:
                return {"ok": False, "error": "Device color must be #RRGGBB or 'inherit'"}
        elif action == "order":
            raw = str(request.get("value", "")).strip().lower()
            if raw in ("inherit", "default", "rgb", ""):
                ov.color_order = None
            elif raw in VALID_COLOR_ORDERS:
                ov.color_order = raw
            else:
                return {"ok": False, "error": f"Color order must be one of: {', '.join(VALID_COLOR_ORDERS)}"}
        else:
            return {"ok": False, "error": f"Unknown device action '{action}'"}

        if dev.id in self._device_overrides and self._device_overrides[dev.id].is_default():
            self._device_overrides.pop(dev.id, None)

        self._dirty = True
        self._save_state()
        logger.info("Device '%s' updated (%s=%s)", dev.display_name, action, request.get("value"))
        return self._status_payload()

    def _handle_command(self, request: dict[str, Any]) -> dict[str, Any]:
        cmd = str(request.get("cmd", "")).strip().lower()

        if cmd == "status":
            return self._status_payload()

        if cmd == "mode":
            name = str(request.get("value", "")).strip()
            try:
                self._effect = self._effects_cache.get(name) or get_effect(name)
            except KeyError as exc:
                return {"ok": False, "error": exc.args[0] if exc.args else str(exc)}
            self._dirty = True
            self._save_state()
            logger.info("Mode changed to '%s'", self._effect.name)
            return self._status_payload()

        if cmd == "brightness":
            try:
                value = int(request.get("value"))  # type: ignore[arg-type]
            except (TypeError, ValueError):
                return {"ok": False, "error": "Brightness must be an integer between 0 and 100"}
            if not 0 <= value <= 100:
                return {"ok": False, "error": "Brightness must be between 0 and 100"}
            self._brightness = value
            self._dirty = True
            self._save_state()
            logger.info("Brightness set to %d%%", self._brightness)
            return self._status_payload()

        if cmd == "color":
            primary = request.get("primary")
            secondary = request.get("secondary")
            accent = request.get("accent")
            if primary is not None and not is_valid_hex_color(primary):
                return {"ok": False, "error": "Primary color must be #RRGGBB"}
            if secondary is not None and not is_valid_hex_color(secondary):
                return {"ok": False, "error": "Secondary color must be #RRGGBB"}
            if accent is not None and not is_valid_hex_color(accent):
                return {"ok": False, "error": "Accent color must be #RRGGBB"}
            if primary is None and secondary is None and accent is None:
                return {"ok": False, "error": "Provide primary, secondary, and/or accent #RRGGBB color"}

            self._palette_mgr.set_custom_colors(
                primary=normalize_hex_color(primary) if primary is not None else None,
                secondary=normalize_hex_color(secondary) if secondary is not None else None,
                accent=normalize_hex_color(accent) if accent is not None else None,
            )
            if request.get("disable_sync", True):
                self._sync_matugen = False
            self._dirty = True
            self._save_state()
            logger.info(
                "Custom color set (primary=%s secondary=%s accent=%s sync=%s)",
                primary,
                secondary,
                accent,
                self._sync_matugen,
            )
            return self._status_payload()

        if cmd == "effect_param":
            eff_name = str(request.get("effect", "")).strip()
            key = str(request.get("key", "")).strip()
            if eff_name not in self._effects_cache:
                return {"ok": False, "error": f"Unknown effect '{eff_name}'"}
            if key == "reset":
                self._config.effects.pop(eff_name, None)
            else:
                try:
                    val = float(request.get("value"))  # type: ignore[arg-type]
                except (TypeError, ValueError):
                    return {"ok": False, "error": "Effect parameter value must be numeric"}
                params = dict(self._config.effects.get(eff_name, {}))
                params[key] = val
                self._config.effects[eff_name] = params
            self._dirty = True
            self._save_state()
            logger.info("Effect param updated: %s.%s=%s", eff_name, key, request.get("value"))
            return self._status_payload()

        if cmd == "device":
            return self._handle_device_command(request)

        if cmd == "role":
            role = str(request.get("value", "")).strip().lower()
            if role not in VALID_ROLES:
                return {"ok": False, "error": f"Role must be one of: {', '.join(VALID_ROLES)}"}
            self._theme_role = role
            self._sync_matugen = True
            self._palette_mgr.reload(force=True)
            self._dirty = True
            self._save_state()
            logger.info("Matugen theme role set to '%s'", self._theme_role)
            return self._status_payload()

        if cmd == "sync":
            raw_val = request.get("value", "toggle")
            if isinstance(raw_val, bool):
                self._sync_matugen = raw_val
            elif str(raw_val).lower() == "toggle":
                self._sync_matugen = not self._sync_matugen
            elif str(raw_val).lower() in ("on", "true", "1"):
                self._sync_matugen = True
            elif str(raw_val).lower() in ("off", "false", "0"):
                self._sync_matugen = False
            else:
                return {"ok": False, "error": "sync value must be toggle, on, or off"}
            if self._sync_matugen:
                self._palette_mgr.reload(force=True)
            self._dirty = True
            self._save_state()
            logger.info("Matugen sync set to %s", self._sync_matugen)
            return self._status_payload()

        if cmd == "reload":
            self._palette_mgr.reload(force=True)
            self._dirty = True
            return self._status_payload()

        if cmd == "quit":
            logger.info("Shutdown requested via IPC")
            self._stop_event.set()
            return {"ok": True, "message": "shutting down"}

        return {"ok": False, "error": f"Unknown command '{cmd}'"}

    async def _handle_client(
        self,
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
    ) -> None:
        try:
            raw_line = await asyncio.wait_for(reader.readline(), timeout=2.0)
            if not raw_line:
                return
            try:
                request = json.loads(raw_line.decode("utf-8"))
                if not isinstance(request, dict):
                    response: dict[str, Any] = {"ok": False, "error": "Request must be a JSON object"}
                else:
                    response = self._handle_command(request)
            except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                response = {"ok": False, "error": f"Invalid JSON: {exc}"}

            writer.write((json.dumps(response) + "\n").encode("utf-8"))
            await writer.drain()
        except asyncio.TimeoutError:
            logger.debug("Client timed out without sending a command")
        except OSError as exc:
            logger.debug("Client socket error: %s", exc)
        finally:
            writer.close()
            try:
                await writer.wait_closed()
            except OSError:
                pass

    def _any_animated(self, summaries: list[DeviceSummary]) -> bool:
        for dev in summaries:
            ov = self._device_overrides.get(dev.id)
            if ov and not ov.enabled:
                continue
            eff = self._effects_cache.get(ov.mode) if (ov and ov.mode) else self._effect
            if eff is not None and not eff.is_static:
                return True
        return False

    async def _render_loop(self) -> None:
        loop = asyncio.get_running_loop()
        frame_interval = 1.0 / max(1, self._config.daemon.fps)
        last_mtime_check = 0.0
        was_connected = False
        last_device_count = 0

        while not self._stop_event.is_set():
            tick_start = time.monotonic()

            if self._sync_matugen and (tick_start - last_mtime_check) >= self._config.palette.poll_mtime_sec:
                last_mtime_check = tick_start
                if self._palette_mgr.reload(force=False):
                    self._dirty = True

            connected = await loop.run_in_executor(self._worker, self._backend.ensure_connected)
            summaries = self._backend.device_summaries() if connected else []
            if (connected and not was_connected) or (len(summaries) != last_device_count):
                self._dirty = True
            was_connected = connected
            last_device_count = len(summaries)

            if connected and summaries and (self._dirty or self._any_animated(summaries)):
                global_palette = self._palette_mgr.active_palette(self._sync_matugen, self._theme_role)
                elapsed = tick_start - self._start_time
                frames: list[list[tuple[int, int, int]]] = []
                brightnesses: list[int] = []
                color_orders: list[str] = []

                for dev in summaries:
                    ov = self._device_overrides.get(dev.id)
                    dev_order = ov.color_order if (ov and ov.color_order) else "rgb"
                    if ov and not ov.enabled:
                        frames.append([(0, 0, 0)] * dev.leds)
                        brightnesses.append(0)
                        color_orders.append(dev_order)
                        continue

                    eff = (
                        self._effects_cache.get(ov.mode, self._effect)
                        if (ov and ov.mode)
                        else self._effect
                    )
                    if ov and ov.color:
                        dev_palette = Palette(
                            primary=parse_hex_color(ov.color, global_palette.primary),
                            secondary=global_palette.secondary,
                            accent=global_palette.accent,
                            source="custom",
                        )
                    else:
                        dev_palette = global_palette

                    dev_brightness = (
                        ov.brightness
                        if (ov and ov.brightness is not None)
                        else self._brightness
                    )
                    params = self._config.effects.get(eff.name, {})
                    frames.append(
                        eff.render(
                            EffectContext(
                                palette=dev_palette,
                                t=elapsed,
                                led_count=dev.leds,
                                params=params,
                            )
                        )
                    )
                    brightnesses.append(dev_brightness)
                    color_orders.append(dev_order)

                force_push = self._dirty
                self._dirty = False
                await loop.run_in_executor(
                    self._worker,
                    lambda: self._backend.push_frames(
                        frames,
                        brightnesses,
                        color_orders=color_orders,
                        force=force_push,
                    ),
                )
            elif connected and not summaries:
                self._dirty = False

            sleep_for = frame_interval - (time.monotonic() - tick_start)
            if sleep_for > 0:
                try:
                    await asyncio.wait_for(self._stop_event.wait(), timeout=sleep_for)
                except asyncio.TimeoutError:
                    pass

    async def run(self) -> None:
        """Start Unix socket server and render loop until stopped."""
        self._palette_mgr.reload(force=True)
        self._socket_path.parent.mkdir(parents=True, exist_ok=True)
        if self._socket_path.exists():
            self._socket_path.unlink()

        self._server = await asyncio.start_unix_server(
            self._handle_client,
            path=str(self._socket_path),
        )
        os.chmod(self._socket_path, 0o600)

        loop = asyncio.get_running_loop()
        for sig in (signal.SIGINT, signal.SIGTERM):
            loop.add_signal_handler(sig, self._stop_event.set)

        logger.info(
            "rgbd started (socket=%s, mode=%s, brightness=%d%%, dry_run=%s)",
            self._socket_path,
            self._effect.name,
            self._brightness,
            self._dry_run,
        )

        try:
            await self._render_loop()
        finally:
            await self._shutdown()

    async def _shutdown(self) -> None:
        if self._server is not None:
            self._server.close()
            await self._server.wait_closed()
        loop = asyncio.get_running_loop()
        await loop.run_in_executor(self._worker, self._backend.close)
        self._worker.shutdown(wait=True)
        if self._socket_path.exists():
            try:
                self._socket_path.unlink()
            except OSError:
                pass
        logger.info("rgbd stopped")


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="rgbd", description="Lightweight ARGB lighting daemon")
    parser.add_argument(
        "--config",
        type=Path,
        default=None,
        help=f"Path to config.toml (default: {default_config_path()})",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Log rendered colors without connecting to OpenRGB",
    )
    parser.add_argument(
        "--log-level",
        default=None,
        choices=["DEBUG", "INFO", "WARNING", "ERROR"],
        help="Override log level from config",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    config = load_config(args.config)
    level_name = args.log_level or config.daemon.log_level
    logging.basicConfig(
        level=getattr(logging, level_name, logging.INFO),
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        datefmt="%H:%M:%S",
    )
    daemon = RGBDaemon(config, dry_run=args.dry_run)
    try:
        asyncio.run(daemon.run())
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
