"""Elevated RowStatusCard with live cropped Genshin row slice, pulse dot, and wait timer."""

from __future__ import annotations

import time
from typing import Optional

from PyQt5.QtCore import Qt, QTimer
from PyQt5.QtGui import QColor, QImage, QPainter, QPixmap
from PyQt5.QtWidgets import QFrame, QHBoxLayout, QLabel, QProgressBar, QVBoxLayout, QWidget

from ...core.history import format_duration
from ...core.models import ReviewStatus


class _PulseDot(QWidget):
    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setFixedSize(14, 14)
        self._color = QColor("#6C76A3")
        self._pulsing = False
        self._phase = False

        self._timer = QTimer(self)
        self._timer.setInterval(650)
        self._timer.timeout.connect(self._flip)

    def set_state(self, color: QColor, pulsing: bool) -> None:
        self._color = color
        self._pulsing = pulsing
        if pulsing and not self._timer.isActive():
            self._timer.start()
        elif not pulsing and self._timer.isActive():
            self._timer.stop()
            self._phase = False
        self.update()

    def _flip(self) -> None:
        self._phase = not self._phase
        self.update()

    def paintEvent(self, event) -> None:  # type: ignore[override]
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        if self._pulsing and self._phase:
            halo = QColor(self._color)
            halo.setAlpha(90)
            p.setBrush(halo)
            p.drawEllipse(0, 0, 14, 14)
        p.setBrush(self._color)
        p.drawEllipse(3, 3, 8, 8)


class RowStatusCard(QFrame):
    """Status card for 关卡 / 预览信息 / 图片资产 with live real-frame crop slice."""

    def __init__(self, title: str, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("RowStatusCard")
        self._review_started_at: Optional[float] = None

        outer = QVBoxLayout(self)
        outer.setContentsMargins(14, 10, 14, 10)
        outer.setSpacing(7)

        # Top section: dot + title/detail + status badge
        top_row = QHBoxLayout()
        top_row.setSpacing(10)

        self.dot = _PulseDot(self)
        top_row.addWidget(self.dot, 0, Qt.AlignTop)

        center = QVBoxLayout()
        center.setSpacing(3)

        top_line = QHBoxLayout()
        self.title_lbl = QLabel(title)
        self.title_lbl.setStyleSheet("font-size: 14px; font-weight: bold; color: #FFFFFF; background: transparent;")
        self.wait_lbl = QLabel("")
        self.wait_lbl.setStyleSheet("font-size: 11px; color: #F0CF7A; font-family: 'Consolas', 'Microsoft YaHei UI'; background: transparent;")
        top_line.addWidget(self.title_lbl)
        top_line.addStretch(1)
        top_line.addWidget(self.wait_lbl)
        center.addLayout(top_line)

        self.detail_lbl = QLabel("等待检测…")
        self.detail_lbl.setStyleSheet("font-size: 11px; color: #95A2D0; background: transparent;")
        center.addWidget(self.detail_lbl)

        self.conf_bar = QProgressBar()
        self.conf_bar.setRange(0, 100)
        self.conf_bar.setValue(0)
        self.conf_bar.setTextVisible(False)
        self.conf_bar.setFixedHeight(4)
        self.conf_bar.setStyleSheet(
            "QProgressBar { background-color: #121524; border: none; border-radius: 2px; }"
            "QProgressBar::chunk { background-color: #566399; border-radius: 2px; }"
        )
        center.addWidget(self.conf_bar)
        top_row.addLayout(center, 1)

        self.badge_lbl = QLabel("未检测")
        self.badge_lbl.setAlignment(Qt.AlignCenter)
        self.badge_lbl.setMinimumWidth(98)
        self.badge_lbl.setMinimumHeight(32)
        self.badge_lbl.setStyleSheet(
            "background-color: #272E4F; color: #BAC5E8; border-radius: 7px; padding: 5px 10px; font-weight: bold;"
        )
        top_row.addWidget(self.badge_lbl)
        outer.addLayout(top_row)

        # Bottom section: live cropped pixel strip from Genshin
        self.crop_lbl = QLabel("实景裁剪预览（开始监测或导入截图后同步显示）")
        self.crop_lbl.setAlignment(Qt.AlignCenter)
        self.crop_lbl.setFixedHeight(38)
        self.crop_lbl.setStyleSheet(
            "background-color: #101322; color: #6B77A6; border: 1px solid rgba(255,255,255,0.08); "
            "border-radius: 7px; font-size: 11px;"
        )
        outer.addWidget(self.crop_lbl)

        self._wait_timer = QTimer(self)
        self._wait_timer.setInterval(1000)
        self._wait_timer.timeout.connect(self._refresh_wait_text)
        self._wait_timer.start()

    def _refresh_wait_text(self) -> None:
        if self._review_started_at is not None:
            elapsed = max(0.0, time.time() - self._review_started_at)
            self.wait_lbl.setText(f"已等待 {format_duration(elapsed)}")
        else:
            self.wait_lbl.setText("")

    def set_crop_image(self, qimg: Optional[QImage]) -> None:
        if qimg is None or qimg.isNull():
            return
        pm = QPixmap.fromImage(qimg).scaled(
            max(140, self.crop_lbl.width() - 8),
            34,
            Qt.KeepAspectRatio,
            Qt.SmoothTransformation,
        )
        self.crop_lbl.setPixmap(pm)

    def update_state(
        self,
        status: ReviewStatus,
        confidence: float,
        ocr_text: str,
        seen_reviewing: bool,
        reviewing_started_at: Optional[float] = None,
        crop_image: Optional[QImage] = None,
    ) -> None:
        palette = {
            ReviewStatus.NONE: ("#242B4A", "#A9B5DD", "无审核标记", False),
            ReviewStatus.REVIEWING: ("#4A3F20", "#F0CF7A", "审核中", True),
            ReviewStatus.APPROVED: ("#1D4429", "#9DE85C", "审核通过", False),
            ReviewStatus.REJECTED: ("#522228", "#FF7878", "审核未通过", False),
            ReviewStatus.UNKNOWN: ("#343954", "#C6CCE0", "待确认", False),
        }
        bg, fg, text, pulse = palette[status]
        self._review_started_at = reviewing_started_at if status == ReviewStatus.REVIEWING else None
        self._refresh_wait_text()

        self.dot.set_state(QColor(fg), pulse)
        self.badge_lbl.setText(text)
        self.badge_lbl.setStyleSheet(
            f"background-color: {bg}; color: {fg}; border: 1px solid {fg}; "
            f"border-radius: 7px; padding: 5px 10px; font-weight: bold;"
        )

        conf_pct = max(0, min(100, int(round(confidence * 100))))
        self.conf_bar.setValue(conf_pct)
        self.conf_bar.setStyleSheet(
            f"QProgressBar {{ background-color: #121524; border: none; border-radius: 2px; }}"
            f"QProgressBar::chunk {{ background-color: {fg}; border-radius: 2px; }}"
        )

        rev_tag = " · 本轮曾见审核中" if seen_reviewing else ""
        short_ocr = (ocr_text[:13] + "…") if len(ocr_text) > 14 else ocr_text
        ocr_part = f" · OCR: {short_ocr}" if short_ocr else ""
        self.detail_lbl.setText(f"置信度 {conf_pct}%{rev_tag}{ocr_part}")
        self.detail_lbl.setToolTip(f"OCR 原文: {ocr_text}" if ocr_text else "")

        if crop_image is not None:
            self.set_crop_image(crop_image)
