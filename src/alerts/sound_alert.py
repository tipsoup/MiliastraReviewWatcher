"""Multi-preset synthesized chimes and QMediaPlayer + winsound fallback."""

from __future__ import annotations

import math
import struct
import tempfile
import wave
from pathlib import Path
from typing import Optional

from PyQt5.QtCore import QObject, QTimer, QUrl
from PyQt5.QtMultimedia import QMediaContent, QMediaPlayer

from ..core.config import SoundAlertConfig
from ..infra.paths import get_app_dir, get_resource_dir, is_frozen

try:
    import winsound
except ImportError:
    winsound = None  # type: ignore[assignment]


SOUND_PRESETS: dict[str, tuple[str, str, list[tuple[float, float, float]]]] = {
    "celestial": (
        "星辉四音阶（柔和）",
        "chime_celestial.wav",
        [(523.25, 0.00, 0.24), (659.25, 0.13, 0.24), (783.99, 0.26, 0.26), (1046.50, 0.39, 0.55)],
    ),
    "triumph": (
        "凯旋和弦（明快）",
        "chime_triumph.wav",
        [(392.00, 0.00, 0.20), (493.88, 0.10, 0.22), (587.33, 0.20, 0.24), (783.99, 0.30, 0.36), (987.77, 0.42, 0.60)],
    ),
    "crystal": (
        "水晶风铃（清脆）",
        "chime_crystal.wav",
        [(1318.51, 0.00, 0.32), (1975.53, 0.14, 0.48)],
    ),
    "rejected": (
        "未通过低音双响",
        "alert_rejected.wav",
        [(329.63, 0.00, 0.26), (261.63, 0.22, 0.45)],
    ),
}


def _synthesize_wav(out_path: Path, notes: list[tuple[float, float, float]]) -> Path:
    if out_path.exists() and out_path.stat().st_size > 1024:
        return out_path
    out_path.parent.mkdir(parents=True, exist_ok=True)

    sample_rate = 44100
    total_dur = max(start + dur for _, start, dur in notes) + 0.12
    num_samples = int(sample_rate * total_dur)
    buf = [0.0] * num_samples

    for freq, start_s, dur_s in notes:
        i0 = int(start_s * sample_rate)
        i1 = min(num_samples, int((start_s + dur_s) * sample_rate))
        attack = max(1, int(0.015 * sample_rate))
        for i in range(i0, i1):
            t_local = (i - i0) / sample_rate
            env = min(1.0, (i - i0) / attack) * math.exp(-4.0 * t_local / max(0.05, dur_s))
            val = (
                math.sin(2.0 * math.pi * freq * t_local)
                + 0.24 * math.sin(4.0 * math.pi * freq * t_local)
                + 0.08 * math.sin(6.0 * math.pi * freq * t_local)
            )
            buf[i] += 0.28 * env * val

    with wave.open(str(out_path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        frames = bytearray()
        for s in buf:
            clamped = max(-0.98, min(0.98, s))
            frames.extend(struct.pack("<h", int(clamped * 32767)))
        wf.writeframes(bytes(frames))
    return out_path


def ensure_preset_sound(preset_id: str = "celestial", custom_dir: Optional[Path | str] = None) -> Path:
    """Resolve bundled preset WAV or synthesize it on demand."""
    pid = preset_id if preset_id in SOUND_PRESETS else "celestial"
    _, filename, notes = SOUND_PRESETS[pid]

    if custom_dir is not None:
        return _synthesize_wav(Path(custom_dir) / filename, notes)

    bundled = get_resource_dir() / "assets" / "sounds" / filename
    if bundled.exists() and bundled.stat().st_size > 1024:
        return bundled

    if is_frozen():
        target = Path(tempfile.gettempdir()) / "mw_review_watcher" / filename
    else:
        target = get_app_dir() / "assets" / "sounds" / filename
    return _synthesize_wav(target, notes)


def ensure_all_default_sounds(out_dir: Optional[Path | str] = None) -> dict[str, Path]:
    return {pid: ensure_preset_sound(pid, custom_dir=out_dir) for pid in SOUND_PRESETS}


class SoundAlertPlayer(QObject):
    """Plays built-in preset or custom audio file with volume and repeat loop."""

    def __init__(self, parent: Optional[QObject] = None) -> None:
        super().__init__(parent)
        ensure_all_default_sounds()
        self._player = QMediaPlayer(self)
        self._repeat_timer = QTimer(self)
        self._repeat_timer.setSingleShot(True)
        self._repeat_timer.timeout.connect(self._play_next)

        self._remaining = 0
        self._current_path: Optional[Path] = None
        self._current_cfg: Optional[SoundAlertConfig] = None

    def play(self, cfg: SoundAlertConfig, event_kind: str = "approved") -> None:
        self.stop()
        target: Optional[Path] = None

        if event_kind == "rejected" and cfg.play_distinct_rejected:
            target = ensure_preset_sound("rejected")
        elif not cfg.use_builtin and cfg.custom_path:
            cand = Path(cfg.custom_path)
            if cand.exists() and cand.is_file():
                target = cand

        if target is None:
            target = ensure_preset_sound(cfg.preset_id)

        self._current_path = target
        self._current_cfg = cfg
        self._remaining = max(1, int(cfg.repeat_count))
        self._play_next()

    def _play_next(self) -> None:
        if self._remaining <= 0 or self._current_path is None or self._current_cfg is None:
            return
        self._remaining -= 1

        try:
            self._player.stop()
            self._player.setVolume(max(0, min(100, int(self._current_cfg.volume))))
            self._player.setMedia(QMediaContent(QUrl.fromLocalFile(str(self._current_path))))
            self._player.play()
        except Exception:
            if winsound is not None and self._current_path.suffix.lower() == ".wav":
                try:
                    winsound.PlaySound(
                        str(self._current_path),
                        winsound.SND_FILENAME | winsound.SND_ASYNC,
                    )
                except Exception:
                    pass

        if self._remaining > 0:
            interval_ms = max(300, int(self._current_cfg.repeat_interval_sec * 1000))
            self._repeat_timer.start(interval_ms)

    def stop(self) -> None:
        self._remaining = 0
        self._repeat_timer.stop()
        try:
            self._player.stop()
        except Exception:
            pass
        if winsound is not None:
            try:
                winsound.PlaySound(None, winsound.SND_PURGE)
            except Exception:
                pass
