"""Modern Fluent / QQNT-inspired obsidian-slate design system and icon loader."""

from __future__ import annotations

from PyQt5.QtCore import QPointF, Qt
from PyQt5.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap

from ..infra.paths import get_resource_dir


THEME_QSS = """
QMainWindow, QWidget {
    background-color: #0F111A;
    color: #ECF0FF;
    font-family: "Microsoft YaHei UI", "Segoe UI", sans-serif;
    font-size: 13px;
}

QLabel, QCheckBox {
    background-color: transparent;
}

QCheckBox {
    spacing: 8px;
    min-height: 26px;
}

QFrame#AppShell {
    background-color: #0F111A;
    border: 1px solid rgba(255, 255, 255, 0.08);
}

QFrame#TitleBar {
    background-color: #131624;
    border-bottom: 1px solid rgba(255, 255, 255, 0.06);
}

QPushButton#CaptionBtn {
    background-color: transparent;
    color: #9AA6D2;
    border: none;
    border-radius: 6px;
    font-size: 13px;
    min-height: 28px;
    padding: 0px;
}

QPushButton#CaptionBtn:hover {
    background-color: rgba(255, 255, 255, 0.08);
    color: #FFFFFF;
}

QPushButton#CaptionCloseBtn {
    background-color: transparent;
    color: #9AA6D2;
    border: none;
    border-radius: 6px;
    font-size: 14px;
    min-height: 28px;
    padding: 0px;
}

QPushButton#CaptionCloseBtn:hover {
    background-color: #D8404A;
    color: #FFFFFF;
}

QFrame#SidebarRail {
    background-color: #131624;
    border-right: 1px solid rgba(255, 255, 255, 0.06);
}

QPushButton#NavBtn {
    background-color: transparent;
    color: #8E9AC8;
    border: none;
    border-left: 3px solid transparent;
    border-radius: 9px;
    padding: 10px 14px;
    text-align: left;
    font-size: 13px;
    font-weight: 600;
}

QPushButton#NavBtn:hover {
    background-color: rgba(255, 255, 255, 0.05);
    color: #F2F5FF;
}

QPushButton#NavBtn[active="true"] {
    background-color: rgba(110, 140, 255, 0.14);
    color: #FFFFFF;
    border-left: 3px solid #9DE85C;
}

QFrame#Card {
    background-color: #171B2C;
    border: 1px solid rgba(255, 255, 255, 0.07);
    border-radius: 14px;
}

QLabel#CardHeader {
    font-size: 14px;
    font-weight: bold;
    color: #E2E8FF;
    background-color: transparent;
}

QLabel#CardSub {
    font-size: 12px;
    color: #8895C4;
    background-color: transparent;
}

QFrame#RowStatusCard {
    background-color: #1A1F33;
    border: 1px solid rgba(255, 255, 255, 0.08);
    border-radius: 13px;
}

QFrame#KpiCard {
    background-color: #171B2C;
    border: 1px solid rgba(255, 255, 255, 0.07);
    border-radius: 12px;
}

QFrame#ToggleChip {
    background-color: #121524;
    border: 1px solid rgba(255, 255, 255, 0.08);
    border-radius: 10px;
}

QFrame#ToggleChip[active="true"] {
    background-color: rgba(45, 130, 82, 0.16);
    border: 1px solid rgba(157, 232, 92, 0.35);
}

QLabel#SafetyPill {
    background-color: rgba(45, 130, 82, 0.18);
    color: #9DE85C;
    border: 1px solid rgba(157, 232, 92, 0.35);
    border-radius: 11px;
    padding: 3px 10px;
    font-size: 11px;
    font-weight: 600;
}

QPushButton {
    background-color: #242A44;
    color: #EDF1FF;
    border: 1px solid rgba(255, 255, 255, 0.09);
    border-radius: 9px;
    min-height: 32px;
    padding: 5px 14px;
    font-weight: 600;
}

QPushButton:hover {
    background-color: #2D3556;
    border-color: rgba(130, 155, 255, 0.45);
}

QPushButton:pressed {
    background-color: #1E233A;
}

QPushButton#PrimaryBtn {
    background-color: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #2B7E55, stop:1 #369868);
    border: 1px solid rgba(157, 232, 92, 0.45);
    color: #FFFFFF;
    font-size: 14px;
    min-height: 38px;
    padding: 6px 18px;
}

QPushButton#PrimaryBtn:hover {
    background-color: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #349365, stop:1 #40AD77);
}

QPushButton#StopBtn {
    background-color: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #8D3B42, stop:1 #A94850);
    border: 1px solid rgba(255, 130, 130, 0.45);
    color: #FFFFFF;
    font-size: 14px;
    min-height: 38px;
    padding: 6px 18px;
}

QPushButton#StopBtn:hover {
    background-color: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #A2454D, stop:1 #BF525B);
}

QPushButton#DangerBtn {
    background-color: rgba(168, 60, 72, 0.22);
    border: 1px solid rgba(255, 118, 118, 0.35);
    color: #FFD2D6;
}

QPushButton#DangerBtn:hover {
    background-color: rgba(190, 68, 82, 0.36);
}

QComboBox, QLineEdit, QSpinBox, QDoubleSpinBox {
    background-color: #121524;
    color: #F0F4FF;
    border: 1px solid rgba(255, 255, 255, 0.10);
    border-radius: 8px;
    min-height: 32px;
    padding: 4px 10px;
}

QComboBox:focus, QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus {
    border-color: #7D96FF;
}

QComboBox::drop-down {
    border: none;
    width: 24px;
}

QPlainTextEdit {
    background-color: #0B0D16;
    color: #D2DBFF;
    border: 1px solid rgba(255, 255, 255, 0.07);
    border-radius: 10px;
    font-family: "Consolas", "Microsoft YaHei UI", monospace;
    font-size: 12px;
    padding: 8px;
}

QTableWidget {
    background-color: #121524;
    alternate-background-color: #161A2C;
    color: #EAEFFF;
    border: 1px solid rgba(255, 255, 255, 0.07);
    border-radius: 10px;
    gridline-color: rgba(255, 255, 255, 0.05);
    selection-background-color: rgba(110, 140, 255, 0.25);
}

QHeaderView::section {
    background-color: #191E33;
    color: #B4C2F0;
    padding: 8px 10px;
    border: none;
    border-bottom: 1px solid rgba(255, 255, 255, 0.08);
    font-weight: bold;
}

QScrollArea {
    border: none;
    background: transparent;
}

QScrollBar:vertical {
    background: transparent;
    width: 7px;
}

QScrollBar::handle:vertical {
    background: rgba(255, 255, 255, 0.14);
    min-height: 28px;
    border-radius: 3px;
}

QScrollBar::handle:vertical:hover {
    background: rgba(255, 255, 255, 0.28);
}

QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
    height: 0px;
}
"""


def build_app_icon() -> QIcon:
    """Load official-logo-derived icon from assets/, falling back to vector emblem."""
    res_dir = get_resource_dir()
    for candidate in (res_dir / "assets" / "app_icon.png", res_dir / "assets" / "app_icon.ico"):
        if candidate.exists():
            ic = QIcon(str(candidate))
            if not ic.isNull():
                return ic

    pm = QPixmap(64, 64)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    p.setBrush(QColor("#1F2547"))
    p.setPen(QPen(QColor("#9DE85C"), 3))
    p.drawRoundedRect(5, 5, 54, 54, 14, 14)

    path = QPainterPath()
    cx, cy = 32.0, 32.0
    outer, inner = 17.0, 6.0
    pts = [
        QPointF(cx, cy - outer),
        QPointF(cx + inner, cy - inner),
        QPointF(cx + outer, cy),
        QPointF(cx + inner, cy + inner),
        QPointF(cx, cy + outer),
        QPointF(cx - inner, cy + inner),
        QPointF(cx - outer, cy),
        QPointF(cx - inner, cy - inner),
    ]
    path.moveTo(pts[0])
    for pt in pts[1:]:
        path.lineTo(pt)
    path.closeSubpath()
    p.setPen(Qt.NoPen)
    p.setBrush(QColor("#9DE85C"))
    p.drawPath(path)
    p.end()
    return QIcon(pm)
