"""Left navigation rail with app brand, vector-painted icons, live status, and quit button."""

from __future__ import annotations

from typing import Optional

from PyQt5.QtCore import QSize, Qt, pyqtSignal
from PyQt5.QtGui import QColor, QIcon, QPainter, QPen, QPixmap
from PyQt5.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from ... import __version__
from ..theme import build_app_icon


def _draw_nav_icon(kind: str, active: bool) -> QIcon:
    pm = QPixmap(20, 20)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    col = QColor("#9DE85C") if active else QColor("#8E9AC8")
    p.setPen(QPen(col, 1.6))
    p.setBrush(Qt.NoBrush)

    if kind == "dashboard":
        p.drawRoundedRect(2, 2, 7, 7, 1.5, 1.5)
        p.drawRoundedRect(11, 2, 7, 7, 1.5, 1.5)
        p.drawRoundedRect(2, 11, 7, 7, 1.5, 1.5)
        p.drawRoundedRect(11, 11, 7, 7, 1.5, 1.5)
    elif kind == "alerts":
        p.drawRoundedRect(5, 3, 10, 10, 5, 5)
        p.drawLine(3, 14, 17, 14)
        p.drawLine(8, 17, 12, 17)
    elif kind == "settings":
        p.drawEllipse(6, 6, 8, 8)
        p.drawLine(10, 2, 10, 4)
        p.drawLine(10, 16, 10, 18)
        p.drawLine(2, 10, 4, 10)
        p.drawLine(16, 10, 18, 10)
    elif kind == "history":
        p.drawEllipse(3, 3, 14, 14)
        p.drawLine(10, 6, 10, 10)
        p.drawLine(10, 10, 13, 12)
    else:
        p.drawRoundedRect(3, 3, 14, 14, 2, 2)
        p.drawLine(6, 7, 14, 7)
        p.drawLine(6, 10, 14, 10)
        p.drawLine(6, 13, 11, 13)
    p.end()
    return QIcon(pm)


class Sidebar(QFrame):
    page_selected = pyqtSignal(int)
    onboarding_clicked = pyqtSignal()
    quit_clicked = pyqtSignal()

    NAV_ITEMS = [
        ("dashboard", "仪表盘", 0),
        ("alerts", "提醒动作", 1),
        ("settings", "监测与校准", 2),
        ("history", "审核历史", 3),
        ("log", "运行日志", 4),
    ]

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("SidebarRail")
        self.setFixedWidth(184)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 14, 10, 12)
        layout.setSpacing(6)

        brand_row = QHBoxLayout()
        brand_row.setContentsMargins(6, 0, 4, 8)
        brand_row.setSpacing(8)
        icon_lbl = QLabel()
        icon_lbl.setPixmap(build_app_icon().pixmap(28, 28))
        icon_lbl.setStyleSheet("background: transparent;")
        brand_txt = QLabel("审核提示器")
        brand_txt.setStyleSheet("font-size: 14px; font-weight: bold; color: #EFF3FF; background: transparent;")
        brand_row.addWidget(icon_lbl)
        brand_row.addWidget(brand_txt, 1)
        layout.addLayout(brand_row)

        self._buttons: list[tuple[str, QPushButton]] = []
        for kind, label, idx in self.NAV_ITEMS:
            btn = QPushButton(f"  {label}")
            btn.setObjectName("NavBtn")
            btn.setProperty("active", idx == 0)
            btn.setIcon(_draw_nav_icon(kind, idx == 0))
            btn.setIconSize(QSize(18, 18))
            btn.setCursor(Qt.PointingHandCursor)
            btn.clicked.connect(lambda _=False, i=idx: self._select(i))
            layout.addWidget(btn)
            self._buttons.append((kind, btn))

        layout.addStretch(1)

        self.live_pill = QLabel("● 待机中")
        self.live_pill.setAlignment(Qt.AlignCenter)
        self.live_pill.setStyleSheet(
            "background-color: #1A1F36; color: #909DCB; border: 1px solid rgba(255,255,255,0.08); "
            "border-radius: 9px; padding: 7px 8px; font-weight: bold; font-size: 12px;"
        )
        layout.addWidget(self.live_pill)

        self.onboarding_btn = QPushButton("新手引导")
        self.onboarding_btn.setCursor(Qt.PointingHandCursor)
        self.onboarding_btn.setMinimumHeight(30)
        self.onboarding_btn.setStyleSheet(
            "background-color: rgba(140, 240, 104, 0.12); color: #AEE882; "
            "border: 1px solid rgba(140, 240, 104, 0.32); border-radius: 8px; font-size: 12px; font-weight: bold;"
        )
        self.onboarding_btn.clicked.connect(self.onboarding_clicked.emit)
        layout.addWidget(self.onboarding_btn)

        self.quit_btn = QPushButton("退出程序")
        self.quit_btn.setObjectName("DangerBtn")
        self.quit_btn.setCursor(Qt.PointingHandCursor)
        self.quit_btn.clicked.connect(self.quit_clicked.emit)
        layout.addWidget(self.quit_btn)

        ver = QLabel(f"v{__version__} · 只读版")
        ver.setAlignment(Qt.AlignCenter)
        ver.setStyleSheet("color: #636F9C; font-size: 11px; padding-top: 2px; background: transparent;")
        layout.addWidget(ver)

    def _select(self, index: int) -> None:
        self.set_active_index(index)
        self.page_selected.emit(index)

    def set_active_index(self, index: int) -> None:
        for i, (kind, btn) in enumerate(self._buttons):
            active = i == index
            btn.setProperty("active", active)
            btn.setIcon(_draw_nav_icon(kind, active))
            btn.style().unpolish(btn)
            btn.style().polish(btn)

    def set_monitoring_active(self, active: bool) -> None:
        if active:
            self.live_pill.setText("● 监测运行中")
            self.live_pill.setStyleSheet(
                "background-color: rgba(45, 130, 82, 0.22); color: #9DE85C; "
                "border: 1px solid rgba(157, 232, 92, 0.40); "
                "border-radius: 9px; padding: 7px 8px; font-weight: bold; font-size: 12px;"
            )
        else:
            self.live_pill.setText("● 已暂停 / 待机")
            self.live_pill.setStyleSheet(
                "background-color: #1A1F36; color: #909DCB; border: 1px solid rgba(255,255,255,0.08); "
                "border-radius: 9px; padding: 7px 8px; font-weight: bold; font-size: 12px;"
            )
