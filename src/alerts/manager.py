"""Unified AlertManager coordinating sound, image, marquee, webhook, and tray alerts."""

from __future__ import annotations

from typing import Optional

from PyQt5.QtCore import QObject, pyqtSignal
from PyQt5.QtWidgets import QSystemTrayIcon, QWidget

from ..core.config import AppConfig
from ..core.models import AlertEvent
from .image_overlay import FullscreenImageOverlay
from .marquee_overlay import ScrollingMarqueeOverlay
from .sound_alert import SoundAlertPlayer
from .tray_alert import flash_own_window, show_tray_notification
from .webhook_alert import send_webhook_async


SAMPLE_PREVIEW_STAGE = "示例奇域 · 你画我猜"


class AlertManager(QObject):
    """Dispatches user-selected alert channels without touching the target window."""

    webhook_finished = pyqtSignal(bool, str)

    def __init__(
        self,
        config: AppConfig,
        main_window: Optional[QWidget] = None,
        tray_icon: Optional[QSystemTrayIcon] = None,
        parent: Optional[QObject] = None,
    ) -> None:
        super().__init__(parent)
        self.config = config
        self.main_window = main_window
        self.tray_icon = tray_icon

        self.sound_player = SoundAlertPlayer(self)
        self.image_overlay = FullscreenImageOverlay()
        self.marquee_overlay = ScrollingMarqueeOverlay()

    def update_config(self, config: AppConfig) -> None:
        self.config = config

    def set_exclude_from_capture(self, exclude: bool) -> None:
        self.image_overlay.set_exclude_from_capture(exclude)
        self.marquee_overlay.set_exclude_from_capture(exclude)

    def set_tray_icon(self, tray_icon: Optional[QSystemTrayIcon]) -> None:
        self.tray_icon = tray_icon

    def _format_marquee(self, event: AlertEvent) -> str:
        tpl = self.config.marquee.text_template or "【千星奇域审核提示】{stage} · {items} 已审核通过！"
        items_str = "、".join(event.items) if event.items else "审核项"
        try:
            text = tpl.format(stage=event.stage_name or "当前奇域", items=items_str)
        except Exception:
            text = event.message
        if event.kind == "rejected":
            return f"【审核未通过提醒】{event.message}"
        if event.kind == "cleared":
            return f"【审核状态变化】{event.message}"
        return text

    def trigger(self, event: AlertEvent) -> None:
        if self.config.sound.enabled:
            self.sound_player.play(self.config.sound, event_kind=event.kind)

        if self.config.image_overlay.enabled:
            self.image_overlay.show_alert(
                self.config.image_overlay, event.message, event_kind=event.kind
            )

        if self.config.marquee.enabled:
            self.marquee_overlay.show_marquee(
                self.config.marquee, self._format_marquee(event), event_kind=event.kind
            )

        if self.config.webhook.enabled:
            send_webhook_async(
                self.config.webhook,
                event,
                callback=lambda ok, msg: self.webhook_finished.emit(ok, msg),
            )

        if self.config.tray.enabled:
            title = "千星奇域审核提示" if event.kind != "rejected" else "千星奇域审核未通过"
            show_tray_notification(
                self.tray_icon,
                title,
                event.message,
                is_error=(event.kind == "rejected"),
            )

        if self.config.tray.flash_main_window:
            flash_own_window(self.main_window)

    def test_sound(self, event_kind: str = "approved") -> None:
        self.sound_player.play(self.config.sound, event_kind=event_kind)

    def test_image(self) -> None:
        self.image_overlay.show_alert(
            self.config.image_overlay,
            f"{SAMPLE_PREVIEW_STAGE} · 「预览信息」已审核通过！（预览测试）",
            event_kind="approved",
        )

    def test_marquee(self) -> None:
        ev = AlertEvent(
            kind="approved",
            items=["预览信息"],
            item_keys=["preview"],
            stage_name=SAMPLE_PREVIEW_STAGE,
            message=f"{SAMPLE_PREVIEW_STAGE} · 预览信息 已审核通过！",
        )
        self.marquee_overlay.show_marquee(
            self.config.marquee, self._format_marquee(ev), event_kind="approved"
        )

    def test_webhook(self) -> None:
        ev = AlertEvent(
            kind="approved",
            items=["预览信息"],
            item_keys=["preview"],
            stage_name=SAMPLE_PREVIEW_STAGE,
            message=f"{SAMPLE_PREVIEW_STAGE} · 预览信息 已审核通过！（推送测试）",
            wait_seconds=125.0,
        )
        send_webhook_async(
            self.config.webhook,
            ev,
            callback=lambda ok, msg: self.webhook_finished.emit(ok, msg),
        )

    def test_all(self) -> None:
        ev = AlertEvent(
            kind="approved",
            items=["预览信息"],
            item_keys=["preview"],
            stage_name=SAMPLE_PREVIEW_STAGE,
            message=f"{SAMPLE_PREVIEW_STAGE} · 预览信息 已审核通过！（测试提醒）",
            wait_seconds=125.0,
        )
        self.trigger(ev)

    def dismiss_all(self) -> None:
        self.sound_player.stop()
        self.image_overlay.dismiss()
        self.marquee_overlay.dismiss()
