"""Synchronous OpenRGB SDK backend and dry-run backend.

All methods on backend instances are synchronous and intended to be called from
a single dedicated worker thread owned by the daemon.
"""

from __future__ import annotations

import logging
import re
import time
from abc import ABC, abstractmethod
from collections import Counter
from dataclasses import dataclass
from typing import Any

from rgbd.config import OpenRGBConfig
from rgbd.palette import RGBColor, rgb_to_hex, scale_brightness

logger = logging.getLogger(__name__)


def _slugify(name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")
    return slug or "device"


@dataclass(frozen=True, slots=True)
class DeviceSummary:
    id: str
    index: int
    name: str
    display_name: str
    leds: int
    zones: list[str]
    mode: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "index": self.index,
            "name": self.name,
            "display_name": self.display_name,
            "leds": self.leds,
            "zones": self.zones,
            "mode": self.mode,
        }


class BaseRGBBackend(ABC):
    """Common interface shared by OpenRGBBackend and DryRunBackend."""

    @property
    @abstractmethod
    def is_connected(self) -> bool: ...

    @abstractmethod
    def ensure_connected(self) -> bool:
        """Ensure backend is ready; returns True if newly connected or already connected."""

    @abstractmethod
    def device_led_counts(self) -> list[int]:
        """Return LED count for each managed device."""

    @abstractmethod
    def device_summaries(self) -> list[DeviceSummary]:
        """Return human-readable device summaries for status output."""

    @abstractmethod
    def push_frames(
        self,
        frames: list[list[RGBColor]],
        brightnesses: list[int] | int,
        *,
        color_orders: list[str] | None = None,
        force: bool = False,
    ) -> bool:
        """Send per-device RGB frames with software brightness scaling and throttling."""

    @abstractmethod
    def close(self) -> None:
        """Release any open connections."""


VALID_COLOR_ORDERS = ("rgb", "grb", "rbg", "gbr", "brg", "bgr")


def _remap_channels(r: int, g: int, b: int, order: str) -> RGBColor:
    if order == "grb":
        return (g, r, b)
    if order == "rbg":
        return (r, b, g)
    if order == "gbr":
        return (g, b, r)
    if order == "brg":
        return (b, r, g)
    if order == "bgr":
        return (b, g, r)
    return (r, g, b)


def _normalize_brightnesses(brightnesses: list[int] | int, count: int) -> list[int]:
    if isinstance(brightnesses, int):
        return [brightnesses] * count
    return brightnesses


def _build_gamma_lut(gamma: float) -> tuple[int, ...]:
    if gamma <= 1.01:
        return tuple(range(256))
    return tuple(int(round(((i / 255.0) ** gamma) * 255.0)) for i in range(256))


class OpenRGBBackend(BaseRGBBackend):
    """Wrapper around openrgb-python with reconnect backoff, Direct mode, and throttling."""

    def __init__(self, config: OpenRGBConfig) -> None:
        self._config = config
        self._gamma_lut: tuple[int, ...] = _build_gamma_lut(config.gamma)
        self._client: Any = None
        self._devices: list[Any] = []
        self._summaries: list[DeviceSummary] = []
        self._last_connect_attempt: float = 0.0
        self._last_device_refresh: float = 0.0
        self._last_push_time: float = 0.0
        self._last_pushed: list[list[RGBColor]] | None = None
        self._warned_disconnected: bool = False
        self._orgb_color_cls: Any = None

    @property
    def is_connected(self) -> bool:
        return self._client is not None

    def ensure_connected(self) -> bool:
        now = time.monotonic()
        if self._client is not None:
            if not self._devices and (now - self._last_device_refresh) >= self._config.reconnect_interval:
                self._last_device_refresh = now
                try:
                    self._client.update()
                    self._discover_devices()
                    if self._devices:
                        logger.info(
                            "Discovered %d OpenRGB device(s) after server startup",
                            len(self._devices),
                        )
                except Exception as exc:  # noqa: BLE001
                    logger.warning("OpenRGB device refresh failed: %s", exc)
                    self._disconnect()
                    return False
            return True

        if (now - self._last_connect_attempt) < self._config.reconnect_interval:
            return False
        self._last_connect_attempt = now

        try:
            from openrgb import OpenRGBClient
            from openrgb.utils import RGBColor as ORGBColor
        except ImportError as exc:
            if not self._warned_disconnected:
                logger.error("openrgb-python is not installed: %s", exc)
                self._warned_disconnected = True
            return False

        try:
            client = OpenRGBClient(
                address=self._config.host,
                port=self._config.port,
                name="rgbd",
            )
        except Exception as exc:  # noqa: BLE001
            if not self._warned_disconnected:
                logger.warning(
                    "OpenRGB SDK server %s:%d unavailable (%s); retrying every %.1fs",
                    self._config.host,
                    self._config.port,
                    exc,
                    self._config.reconnect_interval,
                )
                self._warned_disconnected = True
            return False

        self._client = client
        self._orgb_color_cls = ORGBColor
        self._warned_disconnected = False
        self._last_device_refresh = now
        self._last_pushed = None
        self._discover_devices()
        logger.info(
            "Connected to OpenRGB at %s:%d (%d device(s) managed)",
            self._config.host,
            self._config.port,
            len(self._devices),
        )
        return True

    def _discover_devices(self) -> None:
        assert self._client is not None
        filters = [f.lower() for f in self._config.devices]
        selected: list[Any] = []
        raw_entries: list[tuple[Any, int, list[str], str]] = []

        for dev in self._client.devices:
            if filters and not any(f in dev.name.lower() for f in filters):
                continue

            active_mode = getattr(dev.modes[dev.active_mode], "name", "unknown") if dev.modes else "unknown"
            if self._config.force_direct and dev.modes:
                direct_mode = next(
                    (m for m in dev.modes if m.name.strip().lower() == "direct"),
                    None,
                )
                needs_reset = any(
                    pat.lower() in dev.name.lower()
                    for pat in self._config.reset_direct_devices
                    if pat
                )
                if direct_mode is not None and needs_reset:
                    # Some USB controllers (e.g. ASRock Polychrome) report Direct on cold boot
                    # while still running hardware animations; Off -> Direct cleanly resets the MCU.
                    off_mode = next(
                        (m for m in dev.modes if m.name.strip().lower() == "off"),
                        None,
                    )
                    try:
                        if off_mode is not None:
                            dev.set_mode(off_mode)
                            time.sleep(0.25)
                        dev.set_mode(direct_mode)
                        time.sleep(0.25)
                        active_mode = direct_mode.name
                        logger.info("Performed cold-boot Off->Direct reset on '%s'", dev.name)
                    except Exception as exc:  # noqa: BLE001
                        logger.warning("Could not reset '%s' to Direct mode: %s", dev.name, exc)
                elif direct_mode is not None and active_mode.lower() != "direct":
                    try:
                        dev.set_mode(direct_mode)
                        active_mode = direct_mode.name
                    except Exception as exc:  # noqa: BLE001
                        logger.warning("Could not switch '%s' to Direct mode: %s", dev.name, exc)

            led_count = len(dev.leds)
            if led_count <= 0:
                continue

            selected.append(dev)
            raw_entries.append((dev, led_count, [z.name for z in getattr(dev, "zones", [])], active_mode))

        totals = Counter(dev.name for dev, _, _, _ in raw_entries)
        seen: Counter[str] = Counter()
        summaries: list[DeviceSummary] = []

        for idx, (dev, led_count, zones, active_mode) in enumerate(raw_entries):
            occ = seen[dev.name]
            seen[dev.name] += 1
            dev_id = f"{_slugify(dev.name)}:{occ}"
            display_name = f"{dev.name} #{occ + 1}" if totals[dev.name] > 1 else dev.name
            summaries.append(
                DeviceSummary(
                    id=dev_id,
                    index=idx,
                    name=dev.name,
                    display_name=display_name,
                    leds=led_count,
                    zones=zones,
                    mode=active_mode,
                )
            )

        self._devices = selected
        self._summaries = summaries

    def device_led_counts(self) -> list[int]:
        return [s.leds for s in self._summaries]

    def device_summaries(self) -> list[DeviceSummary]:
        return list(self._summaries)

    def push_frames(
        self,
        frames: list[list[RGBColor]],
        brightnesses: list[int] | int,
        *,
        color_orders: list[str] | None = None,
        force: bool = False,
    ) -> bool:
        if self._client is None:
            return False

        now = time.monotonic()
        min_interval = self._config.min_update_interval_ms / 1000.0
        if not force and (now - self._last_push_time) < min_interval:
            return True

        b_list = _normalize_brightnesses(brightnesses, len(frames))
        orders = color_orders if color_orders is not None else ["rgb"] * len(frames)
        scaled: list[list[RGBColor]] = [
            [_remap_channels(*scale_brightness(c, b), order) for c in dev_frame]
            for dev_frame, b, order in zip(frames, b_list, orders)
        ]
        if not force and self._last_pushed == scaled:
            return True

        try:
            color_cls = self._orgb_color_cls
            lut = self._gamma_lut
            for dev, dev_colors in zip(self._devices, scaled):
                dev.set_colors(
                    [color_cls(lut[r], lut[g], lut[b]) for r, g, b in dev_colors],
                    fast=True,
                )
        except Exception as exc:  # noqa: BLE001
            logger.warning("OpenRGB connection lost while updating LEDs: %s", exc)
            self._disconnect()
            return False

        self._last_push_time = now
        self._last_pushed = scaled
        return True

    def _disconnect(self) -> None:
        if self._client is not None:
            try:
                self._client.disconnect()
            except Exception:  # noqa: BLE001
                pass
        self._client = None
        self._devices = []
        self._summaries = []
        self._last_pushed = None

    def close(self) -> None:
        self._disconnect()


class DryRunBackend(BaseRGBBackend):
    """Virtual backend that logs rendered colors without touching OpenRGB."""

    def __init__(self, config: OpenRGBConfig) -> None:
        self._config = config
        self._summaries = [
            DeviceSummary(
                id="virtual_motherboard_argb:0",
                index=0,
                name="Virtual Motherboard ARGB",
                display_name="Virtual Motherboard ARGB",
                leds=12,
                zones=["ARGB Header 1"],
                mode="Direct",
            ),
            DeviceSummary(
                id="virtual_ram:0",
                index=1,
                name="Virtual RAM",
                display_name="Virtual RAM",
                leds=4,
                zones=["DIMM A2"],
                mode="Direct",
            ),
        ]
        self._last_log_time: float = 0.0
        self._last_pushed: list[list[RGBColor]] | None = None

    @property
    def is_connected(self) -> bool:
        return True

    def ensure_connected(self) -> bool:
        return True

    def device_led_counts(self) -> list[int]:
        return [s.leds for s in self._summaries]

    def device_summaries(self) -> list[DeviceSummary]:
        return list(self._summaries)

    def push_frames(
        self,
        frames: list[list[RGBColor]],
        brightnesses: list[int] | int,
        *,
        color_orders: list[str] | None = None,
        force: bool = False,
    ) -> bool:
        b_list = _normalize_brightnesses(brightnesses, len(frames))
        orders = color_orders if color_orders is not None else ["rgb"] * len(frames)
        scaled: list[list[RGBColor]] = [
            [_remap_channels(*scale_brightness(c, b), order) for c in dev_frame]
            for dev_frame, b, order in zip(frames, b_list, orders)
        ]
        if not force and self._last_pushed == scaled:
            return True

        now = time.monotonic()
        if not force and (now - self._last_log_time) < 1.0:
            self._last_pushed = scaled
            return True

        preview_parts: list[str] = []
        for summary, dev_colors, b in zip(self._summaries, scaled, b_list):
            sample = ", ".join(rgb_to_hex(c) for c in dev_colors[:3])
            suffix = ", ..." if len(dev_colors) > 3 else ""
            preview_parts.append(f"{summary.display_name}({b}%): [{sample}{suffix}]")

        logger.info("[dry-run] %s", " | ".join(preview_parts))
        self._last_log_time = now
        self._last_pushed = scaled
        return True

    def close(self) -> None:
        pass
