"""Matugen palette loading, custom colors, color helpers, and mtime tracking."""

from __future__ import annotations

import colorsys
import json
import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from rgbd.config import PaletteConfig

logger = logging.getLogger(__name__)

RGBColor = tuple[int, int, int]


def parse_hex_color(value: Any, fallback: RGBColor) -> RGBColor:
    """Parse '#RRGGBB' or 'RRGGBB' into an (r, g, b) tuple."""
    if not isinstance(value, str):
        return fallback
    cleaned = value.strip().lstrip("#")
    if len(cleaned) != 6:
        return fallback
    try:
        return (
            int(cleaned[0:2], 16),
            int(cleaned[2:4], 16),
            int(cleaned[4:6], 16),
        )
    except ValueError:
        return fallback


def is_valid_hex_color(value: Any) -> bool:
    """Return True if value is a valid 6-digit hex color string."""
    if not isinstance(value, str):
        return False
    cleaned = value.strip().lstrip("#")
    if len(cleaned) != 6:
        return False
    try:
        int(cleaned, 16)
        return True
    except ValueError:
        return False


def normalize_hex_color(value: str) -> str:
    """Normalize a valid hex string to lowercase '#rrggbb'."""
    cleaned = value.strip().lstrip("#").lower()
    return f"#{cleaned}"


def rgb_to_hex(color: RGBColor) -> str:
    """Format an (r, g, b) tuple as '#rrggbb'."""
    r, g, b = color
    return f"#{r:02x}{g:02x}{b:02x}"


def boost_led_vibrance(color: RGBColor, min_saturation: float) -> RGBColor:
    """Boost washed-out pastel UI colors (like M3 dark mode) so they look vivid on ARGB LEDs."""
    if min_saturation <= 0.0:
        return color
    r, g, b = color[0] / 255.0, color[1] / 255.0, color[2] / 255.0
    h, s, v = colorsys.rgb_to_hsv(r, g, b)
    if s < 0.04:
        return color  # keep true greys/white neutral
    new_s = max(s, min_saturation)
    new_v = max(v, 0.92)
    nr, ng, nb = colorsys.hsv_to_rgb(h, new_s, new_v)
    return (int(round(nr * 255)), int(round(ng * 255)), int(round(nb * 255)))


def scale_brightness(color: RGBColor, brightness: int) -> RGBColor:
    """Scale an RGB color linearly by brightness percentage (0..100)."""
    factor = max(0, min(100, brightness)) / 100.0
    return (
        int(round(color[0] * factor)),
        int(round(color[1] * factor)),
        int(round(color[2] * factor)),
    )


def lerp_color(a: RGBColor, b: RGBColor, t: float) -> RGBColor:
    """Linearly interpolate between two RGB colors with t in [0, 1]."""
    clamped = max(0.0, min(1.0, t))
    return (
        int(round(a[0] + (b[0] - a[0]) * clamped)),
        int(round(a[1] + (b[1] - a[1]) * clamped)),
        int(round(a[2] + (b[2] - a[2]) * clamped)),
    )


VALID_ROLES = ("primary", "secondary", "accent", "highlight")


@dataclass(frozen=True, slots=True)
class Palette:
    primary: RGBColor
    secondary: RGBColor
    accent: RGBColor
    highlight: RGBColor = (255, 180, 171)
    source: str = "fallback"

    def to_dict(self) -> dict[str, str]:
        return {
            "primary": rgb_to_hex(self.primary),
            "secondary": rgb_to_hex(self.secondary),
            "accent": rgb_to_hex(self.accent),
            "highlight": rgb_to_hex(self.highlight),
            "source": self.source,
        }

    def with_role(self, role: str) -> Palette:
        """Return a palette whose primary color is the selected theme role."""
        mapping = {
            "primary": (self.primary, self.secondary),
            "secondary": (self.secondary, self.primary),
            "accent": (self.accent, self.primary),
            "highlight": (self.highlight, self.primary),
        }
        chosen_primary, chosen_secondary = mapping.get(role, (self.primary, self.secondary))
        return Palette(
            primary=chosen_primary,
            secondary=chosen_secondary,
            accent=self.accent,
            highlight=self.highlight,
            source=self.source,
        )


class PaletteManager:
    """Loads matugen palette JSON, manages custom colors, and detects mtime changes."""

    def __init__(self, config: PaletteConfig) -> None:
        self._config = config
        self._path: Path = config.resolved_path()
        self._fallback = Palette(
            primary=parse_hex_color(config.fallback_primary, (137, 180, 250)),
            secondary=parse_hex_color(config.fallback_secondary, (203, 166, 247)),
            accent=parse_hex_color(config.fallback_accent, (245, 194, 231)),
            source="fallback",
        )
        self._matugen_palette: Palette | None = None
        self._custom_palette: Palette | None = None
        self._last_mtime_ns: int | None = None

    @property
    def path(self) -> Path:
        return self._path

    @property
    def custom_palette(self) -> Palette | None:
        return self._custom_palette

    @property
    def matugen_palette(self) -> Palette | None:
        return self._matugen_palette

    def set_custom_colors(
        self,
        *,
        primary: str | None = None,
        secondary: str | None = None,
        accent: str | None = None,
    ) -> Palette:
        """Set manual custom colors used when matugen sync is disabled."""
        base = self._custom_palette or self._fallback
        new_primary = parse_hex_color(primary, base.primary) if primary is not None else base.primary
        new_secondary = (
            parse_hex_color(secondary, base.secondary)
            if secondary is not None
            else base.secondary
        )
        new_accent = parse_hex_color(accent, base.accent) if accent is not None else base.accent
        self._custom_palette = Palette(
            primary=new_primary,
            secondary=new_secondary,
            accent=new_accent,
            highlight=base.highlight,
            source="custom",
        )
        return self._custom_palette

    def active_palette(self, sync_enabled: bool, role: str = "primary") -> Palette:
        """Return matugen palette when sync is enabled and loaded, else custom or fallback."""
        if sync_enabled and self._matugen_palette is not None:
            return self._matugen_palette.with_role(role)
        if self._custom_palette is not None:
            return self._custom_palette
        return self._fallback.with_role(role)

    def reload(self, *, force: bool = False) -> bool:
        """Reload palette JSON if modified (or always when force=True).

        Returns True when the loaded palette changed.
        """
        try:
            stat = self._path.stat()
        except FileNotFoundError:
            if self._matugen_palette is not None:
                logger.warning("Palette file disappeared (%s); using fallback", self._path)
                self._matugen_palette = None
                self._last_mtime_ns = None
                return True
            return False
        except OSError as exc:
            logger.warning("Unable to stat palette file %s: %s", self._path, exc)
            return False

        if not force and self._last_mtime_ns == stat.st_mtime_ns:
            return False

        try:
            raw = json.loads(self._path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            logger.warning("Failed to parse palette file %s: %s", self._path, exc)
            return False

        if not isinstance(raw, dict):
            logger.warning("Palette file %s must contain a JSON object", self._path)
            return False

        min_sat = self._config.min_saturation
        new_palette = Palette(
            primary=boost_led_vibrance(parse_hex_color(raw.get("primary"), self._fallback.primary), min_sat),
            secondary=boost_led_vibrance(parse_hex_color(raw.get("secondary"), self._fallback.secondary), min_sat),
            accent=boost_led_vibrance(parse_hex_color(raw.get("accent"), self._fallback.accent), min_sat),
            highlight=boost_led_vibrance(parse_hex_color(raw.get("highlight"), self._fallback.highlight), min_sat),
            source="matugen",
        )
        changed = new_palette != self._matugen_palette
        self._matugen_palette = new_palette
        self._last_mtime_ns = stat.st_mtime_ns
        if changed or force:
            logger.info(
                "Loaded matugen palette: primary=%s secondary=%s accent=%s",
                rgb_to_hex(new_palette.primary),
                rgb_to_hex(new_palette.secondary),
                rgb_to_hex(new_palette.accent),
            )
        return changed
