"""Effect registry and lookup helpers."""

from __future__ import annotations

from rgbd.effects.audio import AudioReactiveEffect
from rgbd.effects.base import Effect
from rgbd.effects.breathing import BreathingEffect
from rgbd.effects.comet import CometEffect
from rgbd.effects.fire import FireEffect
from rgbd.effects.garland import GarlandEffect
from rgbd.effects.rainbow import RainbowEffect
from rgbd.effects.sparkle import SparkleEffect
from rgbd.effects.static_theme import StaticThemeEffect
from rgbd.effects.theme_wave import ThemeWaveEffect

EFFECT_REGISTRY: dict[str, type[Effect]] = {
    StaticThemeEffect.name: StaticThemeEffect,
    BreathingEffect.name: BreathingEffect,
    RainbowEffect.name: RainbowEffect,
    ThemeWaveEffect.name: ThemeWaveEffect,
    CometEffect.name: CometEffect,
    SparkleEffect.name: SparkleEffect,
    AudioReactiveEffect.name: AudioReactiveEffect,
    GarlandEffect.name: GarlandEffect,
    FireEffect.name: FireEffect,
}


def get_effect(name: str) -> Effect:
    """Instantiate an effect by name or raise KeyError if unknown."""
    cls = EFFECT_REGISTRY.get(name)
    if cls is None:
        available = ", ".join(sorted(EFFECT_REGISTRY))
        raise KeyError(f"Unknown effect '{name}'. Available: {available}")
    return cls()


def list_effect_names() -> list[str]:
    """Return available effect names in display order."""
    return list(EFFECT_REGISTRY.keys())
