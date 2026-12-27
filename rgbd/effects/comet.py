"""Sweeping comet effect with bright head and smooth fading tail."""

from __future__ import annotations

from rgbd.effects.base import Effect, EffectContext
from rgbd.palette import RGBColor, lerp_color


class CometEffect(Effect):
    """Bright comet sweeping across repeating LED segments."""

    name = "comet"
    description = "Glowing comet with fading tail across LEDs"
    is_static = False

    def render(self, ctx: EffectContext) -> list[RGBColor]:
        speed = float(ctx.params.get("speed", 10.0))  # LEDs per second
        tail_length = max(2.0, float(ctx.params.get("tail", 6.0)))
        segment = max(4, int(ctx.params.get("segment_size", 16)))
        seg_len = min(segment, max(1, ctx.led_count))

        head_pos = (ctx.t * speed) % seg_len
        head_color = ctx.palette.primary
        tail_color = ctx.palette.secondary
        base_color = (
            int(ctx.palette.secondary[0] * 0.08),
            int(ctx.palette.secondary[1] * 0.08),
            int(ctx.palette.secondary[2] * 0.08),
        )

        colors: list[RGBColor] = []
        for idx in range(ctx.led_count):
            local = idx % seg_len
            dist = (head_pos - local) % seg_len
            if dist <= tail_length:
                strength = max(0.0, 1.0 - (dist / tail_length)) ** 2.0
                c = lerp_color(tail_color, head_color, strength)
                colors.append(lerp_color(base_color, c, strength))
            else:
                colors.append(base_color)
        return colors
