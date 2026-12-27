"""Smooth traveling wave cycling through matugen/custom theme colors."""

from __future__ import annotations

import math

from rgbd.effects.base import Effect, EffectContext
from rgbd.palette import RGBColor, lerp_color


class ThemeWaveEffect(Effect):
    """Flowing color wave blending primary -> secondary -> accent across LEDs."""

    name = "theme_wave"
    description = "Smooth wave cycling through theme colors"
    is_static = False

    def render(self, ctx: EffectContext) -> list[RGBColor]:
        speed = float(ctx.params.get("speed", 0.25))
        spread = float(ctx.params.get("spread", 0.06))
        stops = (ctx.palette.primary, ctx.palette.secondary, ctx.palette.accent)
        n_stops = len(stops)

        colors: list[RGBColor] = []
        for idx in range(ctx.led_count):
            pos = ((ctx.t * speed) + (idx * spread)) % 1.0
            scaled = pos * n_stops
            i0 = int(scaled) % n_stops
            i1 = (i0 + 1) % n_stops
            frac = 0.5 * (1.0 - math.cos(math.pi * (scaled - math.floor(scaled))))
            colors.append(lerp_color(stops[i0], stops[i1], frac))
        return colors
