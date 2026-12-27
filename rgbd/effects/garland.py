"""Classic 4-channel New Year fairy lights (garland) effect."""

from __future__ import annotations

import math

from rgbd.effects.base import Effect, EffectContext
from rgbd.palette import RGBColor

# Fixed classic holiday garland bulb colors (4 channels)
_BULB_COLORS: tuple[RGBColor, ...] = (
    (255, 22, 22),   # warm red
    (255, 175, 0),   # golden yellow
    (16, 225, 55),   # festive green
    (30, 105, 255),  # royal blue
)

# Strictly alternating / paired blinking patterns (never all 4 lit simultaneously)
_PATTERNS: tuple[tuple[float, float, float, float], ...] = (
    (1.0, 0.06, 1.0, 0.06),  # red + green
    (0.06, 1.0, 0.06, 1.0),  # gold + blue
    (1.0, 0.06, 1.0, 0.06),  # red + green
    (0.06, 1.0, 0.06, 1.0),  # gold + blue
    (1.0, 1.0, 0.06, 0.06),  # warm pair (red + gold)
    (0.06, 0.06, 1.0, 1.0),  # cool pair (green + blue)
    (1.0, 0.06, 0.06, 1.0),  # red + blue
    (0.06, 1.0, 1.0, 0.06),  # gold + green
)


class GarlandEffect(Effect):
    """Fixed-color blinking New Year garland (4-channel classic fairy lights)."""

    name = "garland"
    description = "Classic blinking New Year garland with fixed festive colors"
    is_static = False

    def render(self, ctx: EffectContext) -> list[RGBColor]:
        speed = float(ctx.params.get("speed", 1.2))
        step_f = ctx.t * speed
        step_idx = int(step_f) % len(_PATTERNS)
        next_idx = (step_idx + 1) % len(_PATTERNS)
        frac = step_f - math.floor(step_f)

        # Smooth bulb crossfade during the last 30% of each beat
        blend = 0.0 if frac < 0.70 else (frac - 0.70) / 0.30
        cur_pat = _PATTERNS[step_idx]
        nxt_pat = _PATTERNS[next_idx]
        channel_levels = [
            cur_pat[ch] + (nxt_pat[ch] - cur_pat[ch]) * blend
            for ch in range(4)
        ]

        colors: list[RGBColor] = []
        for idx in range(ctx.led_count):
            bulb_idx = idx if ctx.led_count <= 16 else (idx // 2)
            ch = bulb_idx % 4
            color = _BULB_COLORS[ch]
            shimmer = 0.94 + 0.06 * math.sin(ctx.t * 3.1 + idx * 1.7)
            lvl = channel_levels[ch] * shimmer
            colors.append(
                (
                    int(round(color[0] * lvl)),
                    int(round(color[1] * lvl)),
                    int(round(color[2] * lvl)),
                )
            )
        return colors
