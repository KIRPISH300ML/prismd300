"""Static theme effect synchronized with matugen primary color."""

from __future__ import annotations

from rgbd.effects.base import Effect, EffectContext
from rgbd.palette import RGBColor


class StaticThemeEffect(Effect):
    """Fill all LEDs with the active palette's primary color."""

    name = "static_theme"
    description = "Static color synchronized with matugen theme"
    is_static = True

    def render(self, ctx: EffectContext) -> list[RGBColor]:
        return [ctx.palette.primary] * ctx.led_count
