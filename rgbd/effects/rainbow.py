"""Rainbow wave effect across all LEDs."""

from __future__ import annotations

import colorsys

from rgbd.effects.base import Effect, EffectContext
from rgbd.palette import RGBColor


class RainbowEffect(Effect):
    """Continuous rainbow wave sweeping across LEDs."""

    name = "rainbow"
    description = "Smooth rainbow wave across LEDs"
    is_static = False

    def render(self, ctx: EffectContext) -> list[RGBColor]:
        speed = float(ctx.params.get("speed", 0.15))
        spread = float(ctx.params.get("spread", 0.08))
        base_hue = (ctx.t * speed) % 1.0
        colors: list[RGBColor] = []
        for idx in range(ctx.led_count):
            hue = (base_hue + idx * spread) % 1.0
            r, g, b = colorsys.hsv_to_rgb(hue, 1.0, 1.0)
            colors.append((int(r * 255), int(g * 255), int(b * 255)))
        return colors
