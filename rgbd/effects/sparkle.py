"""Twinkling starlight sparkle effect over a soft theme base."""

from __future__ import annotations

import math

from rgbd.effects.base import Effect, EffectContext
from rgbd.palette import RGBColor, lerp_color


class SparkleEffect(Effect):
    """Smooth twinkling highlights over a soft theme-colored base."""

    name = "sparkle"
    description = "Gentle twinkling stars over theme base"
    is_static = False

    def render(self, ctx: EffectContext) -> list[RGBColor]:
        speed = float(ctx.params.get("speed", 1.8))
        base = (
            int(ctx.palette.primary[0] * 0.25),
            int(ctx.palette.primary[1] * 0.25),
            int(ctx.palette.primary[2] * 0.25),
        )
        spark_color = ctx.palette.secondary

        colors: list[RGBColor] = []
        for idx in range(ctx.led_count):
            # Deterministic per-LED frequency and phase so twinkles look organic and flicker-free
            freq = 0.7 + ((idx * 37) % 19) * 0.09
            phase = ((idx * 97) % 360) * (math.pi / 180.0)
            wave = math.sin(ctx.t * speed * freq + phase) * math.sin(ctx.t * speed * 0.41 + phase * 1.7)
            intensity = max(0.0, (wave - 0.55) / 0.45) ** 2.0
            colors.append(lerp_color(base, spark_color, intensity))
        return colors
