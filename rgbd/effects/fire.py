"""Cozy flickering fireplace / ember effect with fixed warm fire colors."""

from __future__ import annotations

import math

from rgbd.effects.base import Effect, EffectContext
from rgbd.palette import RGBColor, lerp_color

_EMBER: RGBColor = (140, 12, 0)
_ORANGE: RGBColor = (255, 72, 0)
_GOLD: RGBColor = (255, 190, 28)


class FireEffect(Effect):
    """Organic warm flickering fireplace embers and flames."""

    name = "fire"
    description = "Cozy flickering fireplace flames and embers"
    is_static = False

    def render(self, ctx: EffectContext) -> list[RGBColor]:
        speed = float(ctx.params.get("speed", 2.2))
        t = ctx.t * speed

        colors: list[RGBColor] = []
        for idx in range(ctx.led_count):
            # Layered incommensurate sine waves create organic flicker without jitter
            n1 = math.sin(t * 1.3 + idx * 1.9)
            n2 = math.sin(t * 2.7 - idx * 3.1)
            n3 = math.sin(t * 4.3 + idx * 0.7)
            heat = 0.5 + 0.25 * n1 + 0.16 * n2 + 0.09 * n3
            heat = max(0.0, min(1.0, heat))

            if heat < 0.55:
                c = lerp_color(_EMBER, _ORANGE, heat / 0.55)
            else:
                c = lerp_color(_ORANGE, _GOLD, (heat - 0.55) / 0.45)

            intensity = 0.45 + 0.55 * heat
            colors.append(
                (
                    int(round(c[0] * intensity)),
                    int(round(c[1] * intensity)),
                    int(round(c[2] * intensity)),
                )
            )
        return colors
