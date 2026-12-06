"""Custom frameless window title bar with drag, maximize/restore, and safety pill."""

from __future__ import annotations

from typing import Optional

from PyQt5.QtCore import QPoint, Qt, pyqtSignal
from PyQt5.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QWidget

from ... import APP_NAME, __version__
from ...infra.window_capture import is_current_process_admin
from ..theme import build_app_icon


class CustomTitleBar(QFrame):
    """Sleek QQNT/Fluent-style frameless title bar."""

    minimize_clicked = pyqtSignal()
    maximize_clicked = pyqtSignal()
    close_clicked = pyqtSignal()

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("TitleBar")
        self.setFixedHeight(42)
        self._drag_pos: Optional[QPoint] = None

        layout = QHBoxLayout(self)
        layout.setContentsMargins(12, 0, 8, 0)
        layout.setSpacing(10)

        icon_lbl = QLabel()
        icon_lbl.setPixmap(build_app_icon().pixmap(22, 22))
        icon_lbl.setStyleSheet("background: transparent;")
        layout.addWidget(icon_lbl)

        title_lbl = QLabel(f"{APP_NAME}  v{__version__}")
        title_lbl.setStyleSheet("font-size: 13px; font-weight: bold; color: #EFF3FF; background: transparent;")
        layout.addWidget(title_lbl)

        shield = QLabel("只读监测 · 无视窗口遮挡")
        shield.setObjectName("SafetyPill")
        layout.addWidget(shield)

        if is_current_process_admin():
            admin_pill = QLabel("管理员")
            admin_pill.setStyleSheet(
                "background-color: rgba(100, 242, 200, 0.16); color: #64F2C8; "
                "border: 1px solid rgba(100, 242, 200, 0.40); border-radius: 9px; "
                "padding: 2px 8px; font-size: 11px; font-weight: bold;"
            )
            layout.addWidget(admin_pill)

        layout.addStretch(1)

        self.min_btn = QPushButton("—")
        self.min_btn.setObjectName("CaptionBtn")
        self.min_btn.setFixedSize(34, 28)
        self.min_btn.clicked.connect(self.minimize_clicked.emit)

        self.max_btn = QPushButton("□")
        self.max_btn.setObjectName("CaptionBtn")
        self.max_btn.setFixedSize(34, 28)
        self.max_btn.clicked.connect(self.maximize_clicked.emit)

        self.close_btn = QPushButton("✕")
        self.close_btn.setObjectName("CaptionCloseBtn")
        self.close_btn.setFixedSize(34, 28)
        self.close_btn.clicked.connect(self.close_clicked.emit)

        layout.addWidget(self.min_btn)
        layout.addWidget(self.max_btn)
        layout.addWidget(self.close_btn)

    def mousePressEvent(self, event) -> None:  # type: ignore[override]
        if event.button() == Qt.LeftButton:
            win = self.window()
            if win is not None and not win.isMaximized():
                self._drag_pos = event.globalPos() - win.frameGeometry().topLeft()

    def mouseMoveEvent(self, event) -> None:  # type: ignore[override]
        if self._drag_pos is not None and (event.buttons() & Qt.LeftButton):
            win = self.window()
            if win is not None and not win.isMaximized():
                win.move(event.globalPos() - self._drag_pos)

    def mouseReleaseEvent(self, event) -> None:  # type: ignore[override]
        self._drag_pos = None

    def mouseDoubleClickEvent(self, event) -> None:  # type: ignore[override]
        if event.button() == Qt.LeftButton:
            self.maximize_clicked.emit()
