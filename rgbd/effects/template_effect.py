"""Template stub for writing custom lighting effects.

To activate a custom effect:
1. Copy this file (e.g. `rgbd/effects/my_effect.py`) and rename the class.
2. Set a unique `name` and implement `render(self, ctx)`.
3. Register the class in `rgbd/effects/__init__.py` inside `EFFECT_REGISTRY`.
4. Optional: add `[effects.<name>]` parameters to `~/.config/rgbd/config.toml`.
"""

from __future__ import annotations

from rgbd.effects.base import Effect, EffectContext
from rgbd.palette import RGBColor


class TemplateEffect(Effect):
    """Minimal example effect alternating primary and accent colors."""

    name = "template"
    description = "Example stub effect for user customization"
    is_static = True

    def render(self, ctx: EffectContext) -> list[RGBColor]:
        return [
            ctx.palette.primary if idx % 2 == 0 else ctx.palette.accent
            for idx in range(ctx.led_count)
        ]
