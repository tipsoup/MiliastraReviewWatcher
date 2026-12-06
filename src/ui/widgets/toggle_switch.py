"""Animated pill ToggleSwitch widget."""

from __future__ import annotations

from typing import Optional

from PyQt5.QtCore import QEasingCurve, QPropertyAnimation, QRectF, Qt, pyqtProperty
from PyQt5.QtGui import QColor, QPainter
from PyQt5.QtWidgets import QAbstractButton, QWidget


class ToggleSwitch(QAbstractButton):
    """Smooth animated iOS/Fluent-style toggle switch."""

    def __init__(self, parent: Optional[QWidget] = None, checked: bool = False) -> None:
        super().__init__(parent)
        self.setCheckable(True)
        self.setChecked(checked)
        self.setFixedSize(44, 24)
        self.setCursor(Qt.PointingHandCursor)

        self._offset = 1.0 if checked else 0.0
        self._anim = QPropertyAnimation(self, b"knob_offset", self)
        self._anim.setDuration(150)
        self._anim.setEasingCurve(QEasingCurve.OutCubic)
        self.toggled.connect(self._start_anim)

    @pyqtProperty(float)
    def knob_offset(self) -> float:
        return self._offset

    @knob_offset.setter
    def knob_offset(self, val: float) -> None:
        self._offset = val
        self.update()

    def _start_anim(self, checked: bool) -> None:
        self._anim.stop()
        self._anim.setStartValue(self._offset)
        self._anim.setEndValue(1.0 if checked else 0.0)
        self._anim.start()

    def setChecked(self, checked: bool) -> None:  # type: ignore[override]
        super().setChecked(checked)
        self._offset = 1.0 if checked else 0.0
        self.update()

    def paintEvent(self, event) -> None:  # type: ignore[override]
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)

        track_col = QColor("#3A9B64") if self.isChecked() else QColor("#353E66")
        if not self.isEnabled():
            track_col.setAlpha(120)
        p.setBrush(track_col)
        p.drawRoundedRect(QRectF(0, 0, self.width(), self.height()), 12, 12)

        knob_d = self.height() - 6
        x = 3.0 + self._offset * (self.width() - knob_d - 6.0)
        p.setBrush(QColor("#FFFFFF"))
        p.drawEllipse(QRectF(x, 3.0, knob_d, knob_d))
