"""Base interfaces for rgbd lighting effects."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any

from rgbd.palette import Palette, RGBColor


@dataclass(frozen=True, slots=True)
class EffectContext:
    """Frame rendering context passed to an effect."""

    palette: Palette
    t: float
    led_count: int
    params: dict[str, Any] = field(default_factory=dict)


class Effect(ABC):
    """Abstract base class for all lighting effects."""

    name: str = ""
    description: str = ""
    is_static: bool = False

    @abstractmethod
    def render(self, ctx: EffectContext) -> list[RGBColor]:
        """Compute an RGB color for each LED in the range [0, ctx.led_count)."""
