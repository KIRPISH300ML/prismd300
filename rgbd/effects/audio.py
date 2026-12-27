"""Real-time PipeWire audio-reactive effect using parec (stdlib only)."""

from __future__ import annotations

import atexit
import logging
import math
import shutil
import struct
import subprocess
import threading
import time

from rgbd.effects.base import Effect, EffectContext
from rgbd.palette import RGBColor, lerp_color

logger = logging.getLogger(__name__)


class _AudioMonitor:
    """Lazy background PCM reader capturing PipeWire @DEFAULT_MONITOR@."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._proc: subprocess.Popen[bytes] | None = None
        self._last_touch: float = 0.0
        self._level: float = 0.0
        self._peak_env: float = 0.08
        self._running: bool = False
        self._warned_missing: bool = False

    def read_level(self) -> float:
        """Return smoothed audio energy in [0.0, 1.0], starting capture lazily."""
        now = time.monotonic()
        with self._lock:
            self._last_touch = now
            if not self._running:
                self._start_locked()
            return self._level

    def _start_locked(self) -> None:
        parec = shutil.which("parec")
        if not parec:
            if not self._warned_missing:
                logger.warning("parec not found; audio effect will stay idle")
                self._warned_missing = True
            return

        self._running = True
        self._thread = threading.Thread(
            target=self._capture_loop,
            args=(parec,),
            name="rgbd-audio",
            daemon=True,
        )
        self._thread.start()

    def _capture_loop(self, parec_path: str) -> None:
        cmd = [
            parec_path,
            "--format=s16le",
            "--channels=1",
            "--rate=16000",
            "--latency-msec=25",
            "-d",
            "@DEFAULT_MONITOR@",
        ]
        chunk_bytes = 640  # 320 samples = 20ms at 16kHz mono s16le
        try:
            proc = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
            )
            with self._lock:
                self._proc = proc

            assert proc.stdout is not None
            smooth = 0.0
            while True:
                if (time.monotonic() - self._last_touch) > 3.0:
                    break
                data = proc.stdout.read(chunk_bytes)
                if not data:
                    break
                n_samples = len(data) // 2
                if n_samples == 0:
                    continue
                samples = struct.unpack(f"<{n_samples}h", data[: n_samples * 2])
                rms = math.sqrt(sum(s * s for s in samples) / n_samples) / 32768.0

                # Adaptive gain so both quiet and loud tracks look lively
                if rms > self._peak_env:
                    self._peak_env = self._peak_env * 0.85 + rms * 0.15
                else:
                    self._peak_env = max(0.03, self._peak_env * 0.996)

                norm = min(1.0, rms / max(0.03, self._peak_env * 1.1))
                # Fast attack, smooth release
                if norm > smooth:
                    smooth = smooth * 0.35 + norm * 0.65
                else:
                    smooth = smooth * 0.82 + norm * 0.18

                with self._lock:
                    self._level = smooth
        except Exception as exc:  # noqa: BLE001
            logger.warning("Audio monitor stopped: %s", exc)
        finally:
            with self._lock:
                if self._proc is not None:
                    try:
                        self._proc.terminate()
                        self._proc.wait(timeout=1.0)
                    except Exception:  # noqa: BLE001
                        pass
                    self._proc = None
                self._running = False
                self._level = 0.0


    def stop(self) -> None:
        """Terminate parec immediately on daemon shutdown."""
        with self._lock:
            self._last_touch = 0.0
            if self._proc is not None:
                try:
                    self._proc.terminate()
                except Exception:  # noqa: BLE001
                    pass


_AUDIO_MONITOR = _AudioMonitor()
atexit.register(_AUDIO_MONITOR.stop)


class AudioReactiveEffect(Effect):
    """Music-reactive VU meter and beat pulse using PipeWire system audio."""

    name = "audio"
    description = "Real-time music visualizer (PipeWire monitor)"
    is_static = False

    def render(self, ctx: EffectContext) -> list[RGBColor]:
        sensitivity = max(0.2, min(4.0, float(ctx.params.get("sensitivity", 1.0))))
        level = min(1.0, _AUDIO_MONITOR.read_level() * sensitivity)
        segment = max(4, int(ctx.params.get("segment_size", 16)))
        seg_len = min(segment, max(1, ctx.led_count))

        floor_color = (
            int(ctx.palette.primary[0] * 0.10),
            int(ctx.palette.primary[1] * 0.10),
            int(ctx.palette.primary[2] * 0.10),
        )
        lit_exact = level * seg_len

        colors: list[RGBColor] = []
        for idx in range(ctx.led_count):
            local = idx % seg_len
            frac = local / max(1, seg_len - 1)
            bar_color = lerp_color(ctx.palette.primary, ctx.palette.secondary, frac)

            if local + 1 <= lit_exact:
                colors.append(bar_color)
            elif local < lit_exact:
                partial = lit_exact - local
                colors.append(lerp_color(floor_color, bar_color, partial))
            else:
                colors.append(floor_color)
        return colors
