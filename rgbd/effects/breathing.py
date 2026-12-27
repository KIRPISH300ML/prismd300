"""Breathing effect smoothly pulsing between primary and secondary theme colors."""

from __future__ import annotations

import math

from rgbd.effects.base import Effect, EffectContext
from rgbd.palette import RGBColor, lerp_color


class BreathingEffect(Effect):
    """Smooth cosine breathing between palette primary and secondary colors."""

    name = "breathing"
    description = "Smooth breathing between primary and secondary theme colors"
    is_static = False

    def render(self, ctx: EffectContext) -> list[RGBColor]:
        speed = float(ctx.params.get("speed", 0.25))
        phase = 0.5 * (1.0 - math.cos(2.0 * math.pi * speed * ctx.t))
        color = lerp_color(ctx.palette.primary, ctx.palette.secondary, phase)
        return [color] * ctx.led_count
