"""Configuration loading and path resolution for rgbd."""

from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


def expand_path(raw: str) -> Path:
    """Expand environment variables and user home directory in a path string."""
    return Path(os.path.expandvars(os.path.expanduser(raw)))


def default_config_path() -> Path:
    """Return the default user config path respecting XDG_CONFIG_HOME."""
    xdg_config = os.environ.get("XDG_CONFIG_HOME")
    base = Path(xdg_config) if xdg_config else Path.home() / ".config"
    return base / "rgbd" / "config.toml"


def resolve_socket_path(configured: str | None = None) -> Path:
    """Resolve the daemon Unix socket path using config, XDG_RUNTIME_DIR, or /tmp fallback."""
    if configured:
        return expand_path(configured)
    runtime_dir = os.environ.get("XDG_RUNTIME_DIR")
    if runtime_dir:
        return Path(runtime_dir) / "rgbd.sock"
    return Path(f"/tmp/rgbd-{os.getuid()}.sock")


@dataclass(slots=True)
class DaemonConfig:
    socket_path: str = ""
    fps: int = 20
    default_mode: str = "static_theme"
    default_brightness: int = 80
    sync_matugen: bool = True
    log_level: str = "INFO"

    def resolved_socket_path(self) -> Path:
        return resolve_socket_path(self.socket_path or None)


@dataclass(slots=True)
class OpenRGBConfig:
    host: str = "127.0.0.1"
    port: int = 6742
    reconnect_interval: float = 3.0
    min_update_interval_ms: int = 33
    force_direct: bool = True
    reset_direct_devices: list[str] = field(default_factory=lambda: ["asrock"])
    gamma: float = 1.8
    devices: list[str] = field(default_factory=list)


@dataclass(slots=True)
class PaletteConfig:
    path: str = "~/.cache/rgbd/palette.json"
    poll_mtime_sec: float = 2.0
    min_saturation: float = 0.0
    fallback_primary: str = "#89b4fa"
    fallback_secondary: str = "#cba6f7"
    fallback_accent: str = "#f5c2e7"

    def resolved_path(self) -> Path:
        return expand_path(self.path)


@dataclass(slots=True)
class AppConfig:
    daemon: DaemonConfig = field(default_factory=DaemonConfig)
    openrgb: OpenRGBConfig = field(default_factory=OpenRGBConfig)
    palette: PaletteConfig = field(default_factory=PaletteConfig)
    effects: dict[str, dict[str, Any]] = field(
        default_factory=lambda: {
            "breathing": {"speed": 0.25},
            "rainbow": {"speed": 0.15, "spread": 0.08},
        }
    )


def _clamp_int(value: Any, low: int, high: int, default: int) -> int:
    try:
        return max(low, min(high, int(value)))
    except (TypeError, ValueError):
        return default


def _clamp_float(value: Any, low: float, high: float, default: float) -> float:
    try:
        return max(low, min(high, float(value)))
    except (TypeError, ValueError):
        return default


def load_config(path: Path | None = None) -> AppConfig:
    """Load TOML configuration from disk, falling back to safe defaults."""
    cfg_path = path or default_config_path()
    cfg = AppConfig()
    if not cfg_path.is_file():
        return cfg

    with cfg_path.open("rb") as fh:
        raw: dict[str, Any] = tomllib.load(fh)

    if isinstance(d := raw.get("daemon"), dict):
        cfg.daemon = DaemonConfig(
            socket_path=str(d.get("socket_path", "")),
            fps=_clamp_int(d.get("fps", 20), 1, 60, 20),
            default_mode=str(d.get("default_mode", "static_theme")),
            default_brightness=_clamp_int(d.get("default_brightness", 80), 0, 100, 80),
            sync_matugen=bool(d.get("sync_matugen", True)),
            log_level=str(d.get("log_level", "INFO")).upper(),
        )

    if isinstance(o := raw.get("openrgb"), dict):
        raw_devices = o.get("devices", [])
        devices = [str(item) for item in raw_devices] if isinstance(raw_devices, list) else []
        raw_reset = o.get("reset_direct_devices", ["asrock"])
        reset_direct = [str(item) for item in raw_reset] if isinstance(raw_reset, list) else ["asrock"]
        cfg.openrgb = OpenRGBConfig(
            host=str(o.get("host", "127.0.0.1")),
            port=_clamp_int(o.get("port", 6742), 1, 65535, 6742),
            reconnect_interval=_clamp_float(o.get("reconnect_interval", 3.0), 0.5, 60.0, 3.0),
            min_update_interval_ms=_clamp_int(o.get("min_update_interval_ms", 33), 5, 1000, 33),
            force_direct=bool(o.get("force_direct", True)),
            reset_direct_devices=reset_direct,
            gamma=_clamp_float(o.get("gamma", 1.8), 1.0, 3.0, 1.8),
            devices=devices,
        )

    if isinstance(p := raw.get("palette"), dict):
        cfg.palette = PaletteConfig(
            path=str(p.get("path", "~/.cache/rgbd/palette.json")),
            poll_mtime_sec=_clamp_float(p.get("poll_mtime_sec", 2.0), 0.2, 60.0, 2.0),
            min_saturation=_clamp_float(p.get("min_saturation", 0.0), 0.0, 1.0, 0.0),
            fallback_primary=str(p.get("fallback_primary", "#89b4fa")),
            fallback_secondary=str(p.get("fallback_secondary", "#cba6f7")),
            fallback_accent=str(p.get("fallback_accent", "#f5c2e7")),
        )

    if isinstance(e := raw.get("effects"), dict):
        merged = dict(cfg.effects)
        for name, params in e.items():
            if isinstance(params, dict):
                merged[str(name)] = dict(params)
        cfg.effects = merged

    return cfg
