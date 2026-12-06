"""Native-refresh-rate (60..240 Hz) click-through scrolling marquee overlay."""

from __future__ import annotations

import ctypes
import time
from typing import Optional

from PyQt5.QtCore import QPointF, Qt, QTimer
from PyQt5.QtGui import (
    QColor,
    QFont,
    QFontMetrics,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
)
from PyQt5.QtWidgets import QApplication, QWidget

from ..core.config import MarqueeConfig
from ..infra.window_capture import set_window_exclude_from_capture


def compute_target_fps(screen_hz: float, fps_mode: str = "native") -> int:
    """Resolve target marquee FPS clamped to [60, 240]."""
    if fps_mode == "60":
        return 60
    if fps_mode == "120":
        return 120
    hz = int(round(screen_hz)) if screen_hz and screen_hz > 1 else 60
    return max(60, min(240, hz))


class ScrollingMarqueeOverlay(QWidget):
    """Transparent always-on-top scrolling banner with HiDPI cached text and native-Hz timing."""

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setWindowFlags(
            Qt.WindowStaysOnTopHint
            | Qt.FramelessWindowHint
            | Qt.Tool
            | Qt.WindowTransparentForInput
            | Qt.WindowDoesNotAcceptFocus
        )
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WA_ShowWithoutActivating, True)
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)

        self._text = ""
        self._text_color = QColor("#C8FF6B")
        self._accent_color = QColor("#9DE85C")
        self._bg_color = QColor(22, 26, 48, 228)
        self._speed_px = 220.0
        self._remaining_passes = 0
        self._text_x = 0.0
        self._text_width = 100
        self._text_pixmap: Optional[QPixmap] = None
        self._last_tick_ts = 0.0
        self._target_fps = 60
        self._high_res_timer_active = False

        self._timer = QTimer(self)
        self._timer.setTimerType(Qt.PreciseTimer)
        self._timer.timeout.connect(self._tick)

    def _begin_high_res_timer(self) -> None:
        if self._high_res_timer_active:
            return
        try:
            ctypes.windll.winmm.timeBeginPeriod(1)
            self._high_res_timer_active = True
        except Exception:
            pass

    def _end_high_res_timer(self) -> None:
        if not self._high_res_timer_active:
            return
        self._high_res_timer_active = False
        try:
            ctypes.windll.winmm.timeEndPeriod(1)
        except Exception:
            pass

    def show_marquee(
        self,
        cfg: MarqueeConfig,
        text: str,
        event_kind: str = "approved",
    ) -> None:
        self.dismiss()
        screens = QApplication.screens()
        if not screens:
            return
        idx = max(0, min(len(screens) - 1, int(cfg.monitor_index)))
        scr = screens[idx]
        geom = scr.geometry()

        self._text = text
        font = QFont("Microsoft YaHei UI", int(cfg.font_size), QFont.Bold)

        if event_kind == "rejected":
            self._text_color = QColor("#FF8080")
            self._accent_color = QColor("#FF6B6B")
        elif event_kind == "cleared":
            self._text_color = QColor("#F5D882")
            self._accent_color = QColor("#E6C27A")
        else:
            col = QColor(cfg.text_color)
            self._text_color = col if col.isValid() else QColor("#C8FF6B")
            self._accent_color = self._text_color

        bg = QColor(cfg.bg_color)
        if not bg.isValid():
            bg = QColor("#161A30")
        bg.setAlpha(max(25, min(255, int(round(cfg.bg_opacity * 255)))))
        self._bg_color = bg

        self._speed_px = float(max(40, int(cfg.speed_px_per_sec)))
        self._remaining_passes = max(1, int(cfg.repeat_count))

        fm = QFontMetrics(font)
        self._text_width = max(50, fm.horizontalAdvance(self._text))
        bar_h = max(68, fm.height() + 30)

        # Pre-render outlined text onto a HiDPI QPixmap once for <0.2ms paintEvent
        dpr = max(1.0, float(scr.devicePixelRatio() or 1.0))
        pad_x = 12
        pm_w = self._text_width + pad_x * 2
        pm = QPixmap(int(round(pm_w * dpr)), int(round(bar_h * dpr)))
        pm.setDevicePixelRatio(dpr)
        pm.fill(Qt.transparent)

        tp = QPainter(pm)
        tp.setRenderHint(QPainter.Antialiasing)
        tp.setRenderHint(QPainter.TextAntialiasing)
        baseline_y = (bar_h + fm.ascent() - fm.descent()) * 0.5
        path = QPainterPath()
        path.addText(float(pad_x), baseline_y, font, self._text)
        tp.strokePath(path, QPen(QColor(8, 10, 18, 235), 4.5))
        tp.fillPath(path, self._text_color)
        tp.end()
        self._text_pixmap = pm

        if cfg.position == "top":
            # Keep below Genshin's top tab bar (~0.02..0.07*H) so it never blocks '已上传'
            y = geom.top() + max(88, int(round(geom.height() * 0.084)))
        elif cfg.position == "bottom":
            y = geom.bottom() - bar_h - 48
        else:
            y = geom.top() + (geom.height() - bar_h) // 2

        self._target_fps = compute_target_fps(scr.refreshRate(), getattr(cfg, "fps_mode", "native"))
        interval_ms = max(4, int(round(1000.0 / float(self._target_fps))))

        self.setGeometry(geom.left(), y, geom.width(), bar_h)
        self._text_x = float(geom.width())
        self._last_tick_ts = time.perf_counter()

        self._begin_high_res_timer()
        self.show()
        self.raise_()
        self._timer.start(interval_ms)

    def _tick(self) -> None:
        now = time.perf_counter()
        dt = min(0.05, max(0.001, now - self._last_tick_ts))
        self._last_tick_ts = now

        self._text_x -= self._speed_px * dt
        if self._text_x + self._text_width < 0:
            self._remaining_passes -= 1
            if self._remaining_passes <= 0:
                self.dismiss()
                return
            self._text_x = float(self.width())
        self.update()

    def paintEvent(self, event) -> None:  # type: ignore[override]
        if not self._text:
            return
        painter = QPainter(self)

        grad = QLinearGradient(0, 0, self.width(), 0)
        edge_col = QColor(self._bg_color)
        edge_col.setAlpha(max(120, int(self._bg_color.alpha() * 0.72)))
        grad.setColorAt(0.0, edge_col)
        grad.setColorAt(0.15, self._bg_color)
        grad.setColorAt(0.85, self._bg_color)
        grad.setColorAt(1.0, edge_col)
        painter.fillRect(self.rect(), grad)

        line_col = QColor(self._accent_color)
        line_col.setAlpha(185)
        painter.setPen(QPen(line_col, 2))
        painter.drawLine(0, 1, self.width(), 1)
        painter.drawLine(0, self.height() - 2, self.width(), self.height() - 2)

        if self._text_pixmap is not None and not self._text_pixmap.isNull():
            painter.drawPixmap(QPointF(self._text_x - 12.0, 0.0), self._text_pixmap)

    def dismiss(self) -> None:
        self._timer.stop()
        self._end_high_res_timer()
        self._remaining_passes = 0
        self._text_pixmap = None
        self.hide()

    def set_exclude_from_capture(self, exclude: bool) -> None:
        self._exclude_from_capture = bool(exclude)
        if self.isVisible():
            set_window_exclude_from_capture(int(self.winId()), self._exclude_from_capture)

    def showEvent(self, event) -> None:  # type: ignore[override]
        super().showEvent(event)
        set_window_exclude_from_capture(int(self.winId()), getattr(self, "_exclude_from_capture", False))

    def closeEvent(self, event) -> None:  # type: ignore[override]
        self.dismiss()
        super().closeEvent(event)
