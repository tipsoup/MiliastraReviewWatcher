"""Interactive dimmed-spotlight onboarding tutorial overlay."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Optional

from PyQt5.QtCore import QEvent, QPoint, QRect, QRectF, Qt, pyqtSignal
from PyQt5.QtGui import QColor, QKeyEvent, QPainter, QPainterPath, QPen
from PyQt5.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)


@dataclass(frozen=True)
class OnboardingStep:
    title: str
    body_html: str
    target_getter: Callable[[], Optional[QWidget]]
    page_index: int = 0
    badge_text: str = "新手引导"


class OnboardingOverlay(QWidget):
    """Full-window translucent scrim with rounded spotlight cutout and floating tooltip card."""

    finished = pyqtSignal(bool)  # True = completed, False = skipped

    def __init__(
        self,
        parent: QWidget,
        steps: list[OnboardingStep],
        on_switch_page: Optional[Callable[[int], None]] = None,
    ) -> None:
        super().__init__(parent)
        self._steps = steps
        self._on_switch_page = on_switch_page
        self._index = 0
        self._spotlight_rect = QRect()

        self.setAttribute(Qt.WA_StyledBackground, False)
        self.setFocusPolicy(Qt.StrongFocus)
        parent.installEventFilter(self)

        self._card = QFrame(self)
        self._card.setObjectName("OnboardingCard")
        self._card.setFixedWidth(390)
        self._card.setStyleSheet(
            """
            QFrame#OnboardingCard {
                background-color: #161C34;
                border: 1px solid rgba(140, 240, 104, 0.55);
                border-radius: 14px;
            }
            """
        )

        cv = QVBoxLayout(self._card)
        cv.setContentsMargins(18, 16, 18, 16)
        cv.setSpacing(10)

        top_row = QHBoxLayout()
        top_row.setSpacing(8)
        self._badge = QLabel("新手引导 1 / 5")
        self._badge.setStyleSheet(
            "background-color: rgba(140, 240, 104, 0.18); color: #9DE85C; "
            "border: 1px solid rgba(140, 240, 104, 0.42); border-radius: 9px; "
            "padding: 3px 10px; font-size: 11px; font-weight: bold;"
        )
        self._skip_btn = QPushButton("跳过教程")
        self._skip_btn.setCursor(Qt.PointingHandCursor)
        self._skip_btn.setStyleSheet(
            "QPushButton { background: transparent; border: none; color: #8D9AC8; font-size: 12px; padding: 2px 6px; }"
            "QPushButton:hover { color: #DCE4FF; }"
        )
        self._skip_btn.clicked.connect(lambda: self._finish(False))
        top_row.addWidget(self._badge)
        top_row.addStretch(1)
        top_row.addWidget(self._skip_btn)
        cv.addLayout(top_row)

        self._title_lbl = QLabel("")
        self._title_lbl.setWordWrap(True)
        self._title_lbl.setStyleSheet(
            "color: #F2F5FF; font-size: 15px; font-weight: bold; background: transparent;"
        )
        cv.addWidget(self._title_lbl)

        self._body_lbl = QLabel("")
        self._body_lbl.setWordWrap(True)
        self._body_lbl.setTextFormat(Qt.RichText)
        self._body_lbl.setStyleSheet(
            "color: #C7D1F2; font-size: 12.5px; line-height: 1.45; background: transparent;"
        )
        cv.addWidget(self._body_lbl)

        nav_row = QHBoxLayout()
        nav_row.setSpacing(8)
        self._dots_lbl = QLabel("")
        self._dots_lbl.setStyleSheet("color: #7D89B8; font-size: 12px; background: transparent;")

        self._prev_btn = QPushButton("上一步")
        self._prev_btn.setMinimumHeight(32)
        self._prev_btn.setCursor(Qt.PointingHandCursor)
        self._prev_btn.clicked.connect(self.prev_step)

        self._next_btn = QPushButton("下一步")
        self._next_btn.setObjectName("PrimaryBtn")
        self._next_btn.setMinimumHeight(32)
        self._next_btn.setMinimumWidth(96)
        self._next_btn.setCursor(Qt.PointingHandCursor)
        self._next_btn.clicked.connect(self.next_step)

        nav_row.addWidget(self._dots_lbl)
        nav_row.addStretch(1)
        nav_row.addWidget(self._prev_btn)
        nav_row.addWidget(self._next_btn)
        cv.addLayout(nav_row)

        self.setGeometry(parent.rect())
        self._apply_step(0)

    @property
    def current_index(self) -> int:
        return self._index

    @property
    def step_count(self) -> int:
        return len(self._steps)

    def eventFilter(self, watched, event) -> bool:  # type: ignore[override]
        if watched is self.parentWidget() and event.type() == QEvent.Resize:
            self.setGeometry(self.parentWidget().rect())
            self._reposition()
        return super().eventFilter(watched, event)

    def keyPressEvent(self, event: QKeyEvent) -> None:  # type: ignore[override]
        key = event.key()
        if key == Qt.Key_Escape:
            self._finish(False)
            return
        if key in (Qt.Key_Right, Qt.Key_Return, Qt.Key_Enter, Qt.Key_Space):
            self.next_step()
            return
        if key == Qt.Key_Left:
            self.prev_step()
            return
        super().keyPressEvent(event)

    def prev_step(self) -> None:
        if self._index > 0:
            self._apply_step(self._index - 1)

    def next_step(self) -> None:
        if self._index + 1 >= len(self._steps):
            self._finish(True)
        else:
            self._apply_step(self._index + 1)

    def _finish(self, completed: bool) -> None:
        parent = self.parentWidget()
        if parent is not None:
            parent.removeEventFilter(self)
        self.hide()
        self.finished.emit(completed)
        self.deleteLater()

    def _apply_step(self, index: int) -> None:
        if not self._steps:
            self._finish(True)
            return
        self._index = max(0, min(len(self._steps) - 1, index))
        step = self._steps[self._index]

        if self._on_switch_page is not None:
            self._on_switch_page(step.page_index)

        total = len(self._steps)
        self._badge.setText(f"{step.badge_text} {self._index + 1} / {total}")
        self._title_lbl.setText(step.title)
        self._body_lbl.setText(step.body_html)

        dots = "  ".join("●" if i == self._index else "○" for i in range(total))
        self._dots_lbl.setText(dots)
        self._prev_btn.setVisible(self._index > 0)
        self._next_btn.setText("完成引导 ✓" if self._index == total - 1 else "下一步 →")

        self._reposition()
        self.update()
        self.setFocus()

    def _reposition(self) -> None:
        if not self._steps:
            return
        step = self._steps[self._index]
        target = step.target_getter()
        pw = max(320, self.width())
        ph = max(240, self.height())

        parent = self.parentWidget()
        if target is not None and target.isVisible() and parent is not None:
            tl = target.mapTo(parent, QPoint(0, 0))
            spot = QRect(tl, target.size()).adjusted(-6, -6, 6, 6)
            spot = spot.intersected(QRect(8, 8, pw - 16, ph - 16))
            self._spotlight_rect = spot
        else:
            self._spotlight_rect = QRect()

        self._card.adjustSize()
        cw = self._card.width()
        ch = self._card.height()
        margin = 16
        gap = 14

        if self._spotlight_rect.isValid():
            sr = self._spotlight_rect
            # Try below -> above -> right -> left -> centered
            candidates = [
                QPoint(sr.left(), sr.bottom() + gap),
                QPoint(sr.left(), sr.top() - ch - gap),
                QPoint(sr.right() + gap, sr.top()),
                QPoint(sr.left() - cw - gap, sr.top()),
            ]
            chosen: Optional[QPoint] = None
            for pt in candidates:
                x = max(margin, min(pw - cw - margin, pt.x()))
                y = max(margin, min(ph - ch - margin, pt.y()))
                card_rect = QRect(x, y, cw, ch)
                if not card_rect.intersects(sr):
                    chosen = QPoint(x, y)
                    break
            if chosen is None:
                x = max(margin, min(pw - cw - margin, (pw - cw) // 2))
                y = max(margin, min(ph - ch - margin, ph - ch - margin))
                chosen = QPoint(x, y)
            self._card.move(chosen)
        else:
            self._card.move((pw - cw) // 2, (ph - ch) // 2)

    def paintEvent(self, _event) -> None:  # type: ignore[override]
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)

        path = QPainterPath()
        path.setFillRule(Qt.OddEvenFill)
        path.addRect(QRectF(self.rect()))
        if self._spotlight_rect.isValid():
            path.addRoundedRect(QRectF(self._spotlight_rect), 12.0, 12.0)

        p.fillPath(path, QColor(6, 9, 20, 185))

        if self._spotlight_rect.isValid():
            p.setPen(QPen(QColor(140, 240, 104, 75), 6.0))
            p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(QRectF(self._spotlight_rect).adjusted(-2, -2, 2, 2), 14.0, 14.0)

            p.setPen(QPen(QColor("#9DE85C"), 2.0))
            p.drawRoundedRect(QRectF(self._spotlight_rect), 12.0, 12.0)
        p.end()
