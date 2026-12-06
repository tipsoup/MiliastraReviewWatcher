"""Schema-versioned configuration dataclasses and atomic JSON persistence."""

from __future__ import annotations

import json
import os
import tempfile
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from ..infra.paths import get_config_path
from ..vision.multilang import VALID_GAME_LANGUAGES


CURRENT_SCHEMA_VERSION = 4


@dataclass
class MonitorConfig:
    poll_interval_sec: float = 3.0
    debounce_frames: int = 2
    use_ocr: bool = True
    ocr_heartbeat_ticks: int = 10
    capture_mode: str = "auto"  # "auto" | "wgc" | "window_isolated" | "screen"
    exclude_self_from_capture: bool = True
    trigger_mode: str = "transition"  # "transition" | "any_approved" | "all_passed"
    alert_on_reviewing_cleared: bool = True
    alert_on_rejected: bool = True
    reset_on_stage_switch: bool = True
    close_action: str = "minimize_taskbar"  # "minimize_taskbar" | "exit" | "hide_tray"
    close_to_tray: bool = False  # Legacy compat field
    auto_start_monitoring: bool = False
    show_preview_thumbnail: bool = True
    game_language: str = "auto"
    onboarding_completed: bool = False


@dataclass
class RoiCalibrationConfig:
    """Fine offsets in normalized screen coordinates for unusual aspect ratios or UI scaling."""

    x_offset_ratio: float = 0.0
    y_offset_ratio: float = 0.0
    row_height_scale: float = 1.0


@dataclass
class SoundAlertConfig:
    enabled: bool = True
    use_builtin: bool = True
    preset_id: str = "celestial"  # "celestial" | "triumph" | "crystal"
    play_distinct_rejected: bool = True
    custom_path: str = ""
    volume: int = 85
    repeat_count: int = 3
    repeat_interval_sec: float = 1.5


@dataclass
class ImageOverlayConfig:
    enabled: bool = False
    image_path: str = ""
    display_mode: str = "contain"  # "contain" | "cover"
    opacity: float = 0.95
    auto_close_sec: int = 15
    monitor_index: int = 0


@dataclass
class MarqueeConfig:
    enabled: bool = True
    text_template: str = "【千星奇域审核提示】{stage} · {items} 已审核通过！"
    font_size: int = 40
    text_color: str = "#C8FF6B"
    bg_color: str = "#161A30"
    bg_opacity: float = 0.90
    position: str = "top"  # "top" | "middle" | "bottom"
    speed_px_per_sec: int = 220
    fps_mode: str = "native"  # "native" | "120" | "60"
    repeat_count: int = 3
    monitor_index: int = 0


@dataclass
class WebhookConfig:
    enabled: bool = False
    provider: str = "feishu"  # "bark" | "feishu" | "dingtalk" | "wecom" | "discord" | "custom"
    url: str = ""
    secret: str = ""
    custom_title: str = "千星奇域审核提示"
    timeout_sec: float = 5.0


@dataclass
class HudConfig:
    enabled: bool = False
    show_live_crops: bool = False
    opacity: float = 0.94
    pos_x: int = -1
    pos_y: int = -1


@dataclass
class TrayAlertConfig:
    enabled: bool = True
    flash_main_window: bool = True


@dataclass
class AppConfig:
    schema_version: int = CURRENT_SCHEMA_VERSION
    monitor: MonitorConfig = field(default_factory=MonitorConfig)
    roi: RoiCalibrationConfig = field(default_factory=RoiCalibrationConfig)
    sound: SoundAlertConfig = field(default_factory=SoundAlertConfig)
    image_overlay: ImageOverlayConfig = field(default_factory=ImageOverlayConfig)
    marquee: MarqueeConfig = field(default_factory=MarqueeConfig)
    webhook: WebhookConfig = field(default_factory=WebhookConfig)
    hud: HudConfig = field(default_factory=HudConfig)
    tray: TrayAlertConfig = field(default_factory=TrayAlertConfig)

    def clamp(self) -> None:
        self.schema_version = CURRENT_SCHEMA_VERSION

        self.monitor.poll_interval_sec = max(1.0, min(60.0, float(self.monitor.poll_interval_sec)))
        self.monitor.debounce_frames = max(1, min(5, int(self.monitor.debounce_frames)))
        self.monitor.ocr_heartbeat_ticks = max(1, min(100, int(self.monitor.ocr_heartbeat_ticks)))
        if self.monitor.capture_mode not in {"auto", "wgc", "window_isolated", "screen"}:
            self.monitor.capture_mode = "auto"
        if self.monitor.close_action not in {"minimize_taskbar", "exit", "hide_tray"}:
            self.monitor.close_action = "minimize_taskbar"
        if self.monitor.trigger_mode not in {"transition", "any_approved", "all_passed"}:
            self.monitor.trigger_mode = "transition"
        if self.monitor.game_language not in VALID_GAME_LANGUAGES:
            self.monitor.game_language = "auto"

        self.roi.x_offset_ratio = max(-0.08, min(0.08, float(self.roi.x_offset_ratio)))
        self.roi.y_offset_ratio = max(-0.08, min(0.08, float(self.roi.y_offset_ratio)))
        self.roi.row_height_scale = max(0.85, min(1.15, float(self.roi.row_height_scale)))

        if self.sound.preset_id not in {"celestial", "triumph", "crystal"}:
            self.sound.preset_id = "celestial"
        self.sound.volume = max(0, min(100, int(self.sound.volume)))
        self.sound.repeat_count = max(1, min(20, int(self.sound.repeat_count)))
        self.sound.repeat_interval_sec = max(0.3, min(30.0, float(self.sound.repeat_interval_sec)))

        if self.image_overlay.display_mode not in {"contain", "cover"}:
            self.image_overlay.display_mode = "contain"
        self.image_overlay.opacity = max(0.1, min(1.0, float(self.image_overlay.opacity)))
        self.image_overlay.auto_close_sec = max(0, min(600, int(self.image_overlay.auto_close_sec)))
        self.image_overlay.monitor_index = max(0, int(self.image_overlay.monitor_index))

        self.marquee.font_size = max(16, min(120, int(self.marquee.font_size)))
        self.marquee.bg_opacity = max(0.1, min(1.0, float(self.marquee.bg_opacity)))
        if self.marquee.position not in {"top", "middle", "bottom"}:
            self.marquee.position = "top"
        self.marquee.speed_px_per_sec = max(40, min(1000, int(self.marquee.speed_px_per_sec)))
        if self.marquee.fps_mode not in {"native", "120", "60"}:
            self.marquee.fps_mode = "native"
        self.marquee.repeat_count = max(1, min(20, int(self.marquee.repeat_count)))
        self.marquee.monitor_index = max(0, int(self.marquee.monitor_index))

        if self.webhook.provider not in {"bark", "feishu", "dingtalk", "wecom", "discord", "custom"}:
            self.webhook.provider = "feishu"
        self.webhook.timeout_sec = max(1.0, min(20.0, float(self.webhook.timeout_sec)))

        self.hud.opacity = max(0.3, min(1.0, float(self.hud.opacity)))

    def to_dict(self) -> dict[str, Any]:
        self.clamp()
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "AppConfig":
        if not isinstance(data, dict):
            return cls()

        def _merge(dc_cls: type, section: Any):
            if not isinstance(section, dict):
                return dc_cls()
            valid = {f for f in dc_cls.__dataclass_fields__}
            filtered = {k: v for k, v in section.items() if k in valid}
            try:
                return dc_cls(**filtered)
            except TypeError:
                return dc_cls()

        cfg = cls(
            schema_version=CURRENT_SCHEMA_VERSION,
            monitor=_merge(MonitorConfig, data.get("monitor")),
            roi=_merge(RoiCalibrationConfig, data.get("roi")),
            sound=_merge(SoundAlertConfig, data.get("sound")),
            image_overlay=_merge(ImageOverlayConfig, data.get("image_overlay")),
            marquee=_merge(MarqueeConfig, data.get("marquee")),
            webhook=_merge(WebhookConfig, data.get("webhook")),
            hud=_merge(HudConfig, data.get("hud")),
            tray=_merge(TrayAlertConfig, data.get("tray")),
        )
        # Migrate legacy close_to_tray if close_action was not explicitly stored
        raw_mon = data.get("monitor")
        if isinstance(raw_mon, dict) and "close_action" not in raw_mon and "close_to_tray" in raw_mon:
            cfg.monitor.close_action = "minimize_taskbar" if raw_mon["close_to_tray"] else "exit"
        cfg.clamp()
        return cfg


def load_config(path: Path | str | None = None) -> AppConfig:
    cfg_path = Path(path) if path is not None else get_config_path()
    if not cfg_path.exists():
        return AppConfig()
    try:
        raw = cfg_path.read_text(encoding="utf-8")
        data = json.loads(raw)
        return AppConfig.from_dict(data)
    except Exception:
        return AppConfig()


def save_config(config: AppConfig, path: Path | str | None = None) -> Path:
    cfg_path = Path(path) if path is not None else get_config_path()
    cfg_path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(config.to_dict(), ensure_ascii=False, indent=2)
    fd, tmp_name = tempfile.mkstemp(prefix=".cfg_", suffix=".tmp", dir=str(cfg_path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(payload)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp_name, cfg_path)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise
    return cfg_path
