"""Fullscreen celebratory image / GIF overlay with smooth fade-in."""

from __future__ import annotations

from pathlib import Path
from typing import Optional

from PyQt5.QtCore import QEasingCurve, QPropertyAnimation, Qt, QTimer
from PyQt5.QtGui import QColor, QFont, QLinearGradient, QMovie, QPainter, QPixmap
from PyQt5.QtWidgets import QApplication, QLabel, QVBoxLayout, QWidget

from ..core.config import ImageOverlayConfig
from ..infra.window_capture import set_window_exclude_from_capture


class FullscreenImageOverlay(QWidget):
    """Frameless always-on-top fullscreen image/GIF reminder."""

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setWindowFlags(Qt.WindowStaysOnTopHint | Qt.FramelessWindowHint | Qt.Tool)
        self.setAttribute(Qt.WA_ShowWithoutActivating, False)
        self.setFocusPolicy(Qt.StrongFocus)

        self._pixmap: Optional[QPixmap] = None
        self._movie: Optional[QMovie] = None
        self._display_mode = "contain"
        self._fade_anim: Optional[QPropertyAnimation] = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)

        self._media_label = QLabel(self)
        self._media_label.setAlignment(Qt.AlignCenter)
        layout.addWidget(self._media_label)

        self._caption_label = QLabel(self)
        self._caption_label.setAlignment(Qt.AlignCenter)
        self._caption_label.hide()

        self._auto_close_timer = QTimer(self)
        self._auto_close_timer.setSingleShot(True)
        self._auto_close_timer.timeout.connect(self.dismiss)

    def show_alert(
        self,
        cfg: ImageOverlayConfig,
        caption_text: str,
        event_kind: str = "approved",
    ) -> None:
        self.dismiss()

        screens = QApplication.screens()
        if not screens:
            return
        idx = max(0, min(len(screens) - 1, int(cfg.monitor_index)))
        geom = screens[idx].geometry()

        self._display_mode = cfg.display_mode
        self.setGeometry(geom)

        accent = {
            "approved": "#9DE85C",
            "rejected": "#FF7676",
            "cleared": "#F0CF7A",
        }.get(event_kind, "#9DE85C")

        img_path = Path(cfg.image_path) if cfg.image_path else None
        loaded = False
        if img_path is not None and img_path.exists() and img_path.is_file():
            if img_path.suffix.lower() == ".gif":
                movie = QMovie(str(img_path))
                if movie.isValid():
                    self._movie = movie
                    self._media_label.setMovie(movie)
                    movie.start()
                    loaded = True
            else:
                pm = QPixmap(str(img_path))
                if not pm.isNull():
                    self._pixmap = pm
                    self._apply_pixmap(geom.width(), geom.height())
                    loaded = True

        if not loaded:
            self._pixmap = self._build_builtin_banner(geom.width(), geom.height(), caption_text, accent)
            self._media_label.setPixmap(self._pixmap)

        self._caption_label.setStyleSheet(
            f"background-color: rgba(16, 20, 36, 220);"
            f"color: {accent};"
            f"padding: 16px 28px;"
            f"font-family: 'Microsoft YaHei UI';"
            f"font-size: 24px;"
            f"font-weight: bold;"
            f"border-top: 2px solid {accent};"
        )
        self._caption_label.setText(f"{caption_text}   ·   点击画面或按 ESC 关闭此提示")
        self._caption_label.setGeometry(0, geom.height() - 72, geom.width(), 72)
        self._caption_label.show()
        self._caption_label.raise_()

        target_opacity = max(0.1, min(1.0, float(cfg.opacity)))
        self.setWindowOpacity(0.0)
        self.show()
        self.raise_()
        self.activateWindow()

        anim = QPropertyAnimation(self, b"windowOpacity", self)
        anim.setDuration(220)
        anim.setStartValue(0.0)
        anim.setEndValue(target_opacity)
        anim.setEasingCurve(QEasingCurve.OutCubic)
        anim.start()
        self._fade_anim = anim

        if cfg.auto_close_sec > 0:
            self._auto_close_timer.start(int(cfg.auto_close_sec) * 1000)

    def _apply_pixmap(self, w: int, h: int) -> None:
        if self._pixmap is None or self._pixmap.isNull():
            return
        mode = Qt.KeepAspectRatioByExpanding if self._display_mode == "cover" else Qt.KeepAspectRatio
        scaled = self._pixmap.scaled(w, h, mode, Qt.SmoothTransformation)
        self._media_label.setPixmap(scaled)
        self._media_label.setStyleSheet("background-color: #0D101E;")

    @staticmethod
    def _build_builtin_banner(w: int, h: int, caption_text: str, accent: str) -> QPixmap:
        pm = QPixmap(w, h)
        painter = QPainter(pm)
        painter.setRenderHint(QPainter.Antialiasing)

        grad = QLinearGradient(0, 0, w, h)
        grad.setColorAt(0.0, QColor("#121730"))
        grad.setColorAt(0.5, QColor("#1E2852"))
        grad.setColorAt(1.0, QColor("#13263C"))
        painter.fillRect(0, 0, w, h, grad)

        painter.setPen(QColor(accent))
        title_font = QFont("Microsoft YaHei UI", max(26, int(h * 0.048)), QFont.Bold)
        painter.setFont(title_font)
        painter.drawText(0, int(h * 0.34), w, int(h * 0.14), Qt.AlignCenter, "千星奇域 · 审核状态更新")

        painter.setPen(QColor("#F4F7FF"))
        sub_font = QFont("Microsoft YaHei UI", max(16, int(h * 0.026)))
        painter.setFont(sub_font)
        painter.drawText(
            int(w * 0.08), int(h * 0.48), int(w * 0.84), int(h * 0.14),
            Qt.AlignCenter | Qt.TextWordWrap, caption_text,
        )
        painter.end()
        return pm

    def set_exclude_from_capture(self, exclude: bool) -> None:
        self._exclude_from_capture = bool(exclude)
        if self.isVisible():
            set_window_exclude_from_capture(int(self.winId()), self._exclude_from_capture)

    def showEvent(self, event) -> None:  # type: ignore[override]
        super().showEvent(event)
        set_window_exclude_from_capture(int(self.winId()), getattr(self, "_exclude_from_capture", False))

    def mousePressEvent(self, event) -> None:  # type: ignore[override]
        self.dismiss()

    def keyPressEvent(self, event) -> None:  # type: ignore[override]
        if event.key() in (Qt.Key_Escape, Qt.Key_Return, Qt.Key_Space):
            self.dismiss()
        else:
            super().keyPressEvent(event)

    def dismiss(self) -> None:
        self._auto_close_timer.stop()
        if self._fade_anim is not None:
            self._fade_anim.stop()
            self._fade_anim = None
        if self._movie is not None:
            self._movie.stop()
            self._movie = None
        self._pixmap = None
        self._media_label.clear()
        self.hide()
