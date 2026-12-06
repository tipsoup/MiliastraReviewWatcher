"""1:1-inspired authentic Miliastra floating status HUD with pixel-precise DPI-safe layout."""

from __future__ import annotations

import datetime
import time
from typing import Optional

from PyQt5.QtCore import QPoint, QRect, Qt, QTimer, pyqtSignal
from PyQt5.QtGui import QColor, QFont, QImage, QPainter, QPen, QPixmap
from PyQt5.QtWidgets import QApplication, QMenu, QWidget

from ..core.history import format_duration
from ..core.models import ROW_KEYS, ROW_LABELS, ReviewStatus
from ..infra.window_capture import set_window_exclude_from_capture


def _px_font(px: int, bold: bool = False, family: str = "Microsoft YaHei UI") -> QFont:
    f = QFont(family)
    f.setPixelSize(px)
    f.setBold(bold)
    return f


class MiniStatusHud(QWidget):
    """Draggable always-on-top Miliastra-styled floating status card."""

    position_changed = pyqtSignal(int, int)
    live_crops_toggled = pyqtSignal(bool)
    toggle_monitoring_requested = pyqtSignal()
    dismiss_alerts_requested = pyqtSignal()
    restore_requested = pyqtSignal()
    hide_requested = pyqtSignal()
    quit_requested = pyqtSignal()

    BASE_WIDTH = 384
    BASE_HEIGHT = 216
    CROPS_HEIGHT = 330

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setWindowFlags(
            Qt.WindowStaysOnTopHint
            | Qt.FramelessWindowHint
            | Qt.Tool
            | Qt.WindowDoesNotAcceptFocus
        )
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WA_ShowWithoutActivating, True)
        self.setFixedSize(self.BASE_WIDTH, self.BASE_HEIGHT)

        self._monitoring = False
        self._on_uploaded = False
        self._tab_detected = ""
        self._stage_name = ""
        self._publish_ready = False
        self._capture_badge = ""
        self._status_reason = "监测已暂停"
        self._last_update_str = "--:--:--"
        self._pulse_phase = False

        self._statuses: dict[str, ReviewStatus] = {k: ReviewStatus.NONE for k in ROW_KEYS}
        self._reviewing_started_at: dict[str, Optional[float]] = {k: None for k in ROW_KEYS}
        self._row_crops: dict[str, QImage] = {}
        self._show_live_crops = False

        self._drag_offset: Optional[QPoint] = None
        self._btn_crops_rect = QRect(0, 0, 0, 0)
        self._btn_main_rect = QRect(0, 0, 0, 0)
        self._exclude_from_capture = False

        self._tick_timer = QTimer(self)
        self._tick_timer.setInterval(1000)
        self._tick_timer.timeout.connect(self._on_tick)
        self._tick_timer.start()

    def _on_tick(self) -> None:
        self._pulse_phase = not self._pulse_phase
        self.update()

    def set_exclude_from_capture(self, exclude: bool) -> None:
        self._exclude_from_capture = bool(exclude)
        if self.isVisible():
            set_window_exclude_from_capture(int(self.winId()), self._exclude_from_capture)

    def showEvent(self, event) -> None:  # type: ignore[override]
        super().showEvent(event)
        set_window_exclude_from_capture(int(self.winId()), self._exclude_from_capture)

    def set_show_live_crops(self, enabled: bool) -> None:
        self._show_live_crops = bool(enabled)
        self.setFixedSize(self.BASE_WIDTH, self.CROPS_HEIGHT if self._show_live_crops else self.BASE_HEIGHT)
        self.update()

    def apply_position(self, x: int, y: int, opacity: float = 0.94) -> None:
        self.setWindowOpacity(max(0.3, min(1.0, float(opacity))))
        screens = QApplication.screens()
        if x >= 0 and y >= 0:
            self.move(x, y)
            return
        if screens:
            g = screens[0].availableGeometry()
            self.move(g.right() - self.width() - 24, g.top() + 24)

    def update_state(
        self,
        *,
        monitoring: bool,
        on_uploaded: bool,
        statuses: dict[str, ReviewStatus],
        reviewing_started_at: dict[str, Optional[float]],
        stage_name: str = "",
        tab_detected: str = "",
        publish_ready: bool = False,
        capture_badge: str = "",
        status_reason: str = "",
        row_crops: Optional[dict[str, QImage]] = None,
    ) -> None:
        self._monitoring = monitoring
        self._on_uploaded = on_uploaded
        self._statuses = dict(statuses)
        self._reviewing_started_at = dict(reviewing_started_at)
        if stage_name:
            self._stage_name = stage_name
        self._tab_detected = tab_detected
        self._publish_ready = publish_ready
        self._capture_badge = capture_badge
        self._status_reason = status_reason
        if row_crops is not None:
            self._row_crops = dict(row_crops)
        if monitoring or row_crops:
            self._last_update_str = datetime.datetime.now().strftime("%H:%M:%S")
        self.update()

    def _draw_row_icon(self, p: QPainter, key: str, x: int, y: int) -> None:
        p.setPen(QPen(QColor("#DCE3FF"), 1.4))
        p.setBrush(Qt.NoBrush)
        if key == "level":
            p.drawRect(x + 2, y + 4, 10, 9)
            p.drawLine(x + 2, y + 2, x + 2, y + 4)
            p.drawLine(x + 7, y + 2, x + 7, y + 4)
            p.drawLine(x + 12, y + 2, x + 12, y + 4)
        elif key == "preview":
            p.drawRoundedRect(x + 2, y + 2, 10, 12, 2, 2)
            p.drawLine(x + 4, y + 6, x + 10, y + 6)
            p.drawLine(x + 4, y + 9, x + 9, y + 9)
        else:
            p.drawRoundedRect(x + 1, y + 2, 12, 10, 2, 2)
            p.drawLine(x + 3, y + 10, x + 6, y + 6)
            p.drawLine(x + 6, y + 6, x + 9, y + 9)
            p.drawLine(x + 9, y + 9, x + 11, y + 7)

    def paintEvent(self, event) -> None:  # type: ignore[override]
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)

        rect = self.rect().adjusted(2, 2, -2, -2)
        p.setBrush(QColor(34, 38, 66, 240))
        border_col = QColor("#5DBB83") if self._on_uploaded else QColor("#545E91")
        p.setPen(QPen(border_col, 1.5))
        p.drawRoundedRect(rect, 12, 12)

        # 1. Header bar: Pulse dot + Elided Stage Title + 实景/主窗 buttons
        p.setPen(Qt.NoPen)
        if not self._monitoring:
            dot_col = QColor("#7C86AF")
        elif self._on_uploaded:
            dot_col = QColor("#9DE85C") if self._pulse_phase else QColor("#6BC447")
        else:
            dot_col = QColor("#F0B663")
        p.setBrush(dot_col)
        p.drawEllipse(14, 17, 9, 9)

        title_raw = self._stage_name if (self._on_uploaded and self._stage_name) else "千星奇域 · 已上传监测"
        p.setFont(_px_font(13, bold=True))
        p.setPen(QColor("#F4F7FF"))
        max_title_w = self.width() - 152
        title_elided = p.fontMetrics().elidedText(title_raw, Qt.ElideRight, max_title_w)
        p.drawText(30, 10, max_title_w, 24, Qt.AlignVCenter | Qt.TextSingleLine, title_elided)

        self._btn_crops_rect = QRect(self.width() - 112, 10, 48, 24)
        self._btn_main_rect = QRect(self.width() - 58, 10, 44, 24)

        p.setPen(QPen(QColor("#9DE85C") if self._show_live_crops else QColor("#5D689B"), 1))
        p.setBrush(QColor("#244432") if self._show_live_crops else QColor("#2A3054"))
        p.drawRoundedRect(self._btn_crops_rect, 6, 6)
        p.setFont(_px_font(11, bold=True))
        p.setPen(QColor("#9DE85C") if self._show_live_crops else QColor("#CFD8FA"))
        p.drawText(self._btn_crops_rect, Qt.AlignCenter, "实景")

        p.setPen(QPen(QColor("#5D689B"), 1))
        p.setBrush(QColor("#2A3054"))
        p.drawRoundedRect(self._btn_main_rect, 6, 6)
        p.setPen(QColor("#CFD8FA"))
        p.drawText(self._btn_main_rect, Qt.AlignCenter, "主窗")

        # Sub-header: live refresh timestamp + capture badge
        p.setFont(_px_font(11, bold=False, family="Consolas"))
        p.setPen(QColor("#9BA8D6"))
        cap_tag = f" · {self._capture_badge}" if self._capture_badge else ""
        p.drawText(14, 34, self.width() - 28, 18, Qt.AlignVCenter, f"更新 {self._last_update_str}{cap_tag}")

        # 2. 3 Authentic Miliastra Row Bars (pixel-precise for zero DPI clipping)
        row_y = 56
        row_h = 34
        row_gap = 7
        crop_h = 32 if self._show_live_crops else 0
        crop_gap = 6 if self._show_live_crops else 0

        status_style = {
            ReviewStatus.NONE: ("", QColor("#8D97C4")),
            ReviewStatus.REVIEWING: ("/ 审核中", QColor("#C8B998")),
            ReviewStatus.APPROVED: ("/ 审核通过", QColor("#9DE85C")),
            ReviewStatus.REJECTED: ("/ 审核未通过", QColor("#FF7676")),
            ReviewStatus.UNKNOWN: ("/ 待确认", QColor("#AAB2D6")),
        }

        for key in ROW_KEYS:
            box_rect = QRect(12, row_y, self.width() - 24, row_h)
            p.setBrush(QColor(61, 67, 103, 240))
            p.setPen(QPen(QColor(99, 107, 160, 210), 1))
            p.drawRoundedRect(box_rect, 5, 5)

            self._draw_row_icon(p, key, 20, row_y + 10)

            p.setFont(_px_font(13, bold=True))
            p.setPen(QColor("#EFF3FF"))
            p.drawText(42, row_y, 76, row_h, Qt.AlignVCenter, ROW_LABELS[key])

            st = self._statuses.get(key, ReviewStatus.UNKNOWN)
            suffix, st_col = status_style[st]
            if suffix:
                p.setFont(_px_font(13, bold=True))
                p.setPen(st_col)
                p.drawText(120, row_y, 174, row_h, Qt.AlignVCenter, suffix)

            started = self._reviewing_started_at.get(key)
            if st == ReviewStatus.REVIEWING and started is not None:
                elapsed = max(0.0, time.time() - started)
                p.setFont(_px_font(12, bold=True, family="Consolas"))
                p.setPen(QColor("#F0CF7A"))
                p.drawText(self.width() - 84, row_y, 64, row_h, Qt.AlignRight | Qt.AlignVCenter, format_duration(elapsed))

            row_y += row_h + row_gap

            if self._show_live_crops:
                crop_rect = QRect(12, row_y - 2, self.width() - 24, crop_h)
                p.setBrush(QColor(18, 22, 38, 232))
                p.setPen(QPen(QColor(72, 80, 125), 1))
                p.drawRoundedRect(crop_rect, 5, 5)
                qimg = self._row_crops.get(key)
                if qimg is not None and not qimg.isNull():
                    pm = QPixmap.fromImage(qimg).scaled(
                        crop_rect.width() - 6,
                        crop_rect.height() - 4,
                        Qt.KeepAspectRatio,
                        Qt.SmoothTransformation,
                    )
                    dx = crop_rect.x() + (crop_rect.width() - pm.width()) // 2
                    dy = crop_rect.y() + (crop_rect.height() - pm.height()) // 2
                    p.drawPixmap(dx, dy, pm)
                else:
                    p.setFont(_px_font(11))
                    p.setPen(QColor("#6E79A6"))
                    p.drawText(crop_rect, Qt.AlignCenter, "等待实景裁剪…")
                row_y += crop_h + crop_gap

        # 3. Bottom Footer Status Strip
        foot_rect = QRect(12, self.height() - 38, self.width() - 24, 28)
        p.setFont(_px_font(12, bold=True))
        if not self._monitoring:
            foot_bg, foot_fg, foot_txt = QColor("#252B49"), QColor("#9AA7D4"), self._status_reason or "监测已暂停"
        elif self._on_uploaded and self._publish_ready:
            foot_bg, foot_fg, foot_txt = QColor("#20472C"), QColor("#9DE85C"), "✓ 发布按钮已就绪"
        elif self._on_uploaded:
            foot_bg, foot_fg, foot_txt = QColor("#232C4E"), QColor("#B7C6F5"), "已上传页签 · 静默监测中"
        elif self._tab_detected == "本地存档":
            foot_bg, foot_fg, foot_txt = QColor("#44351F"), QColor("#F0C16B"), "当前在「本地存档」页签"
        else:
            foot_bg, foot_fg, foot_txt = QColor("#44351F"), QColor("#F0C16B"), self._status_reason or "未停留在「已上传」页签"

        p.setBrush(foot_bg)
        p.setPen(QPen(foot_fg, 1))
        p.drawRoundedRect(foot_rect, 7, 7)
        p.setPen(foot_fg)
        foot_elided = p.fontMetrics().elidedText(foot_txt, Qt.ElideRight, foot_rect.width() - 16)
        p.drawText(foot_rect, Qt.AlignCenter | Qt.TextSingleLine, foot_elided)

    def mousePressEvent(self, event) -> None:  # type: ignore[override]
        if event.button() == Qt.LeftButton:
            pos = event.pos()
            if self._btn_crops_rect.contains(pos):
                self.set_show_live_crops(not self._show_live_crops)
                self.live_crops_toggled.emit(self._show_live_crops)
                return
            if self._btn_main_rect.contains(pos):
                self.restore_requested.emit()
                return
            self._drag_offset = event.globalPos() - self.frameGeometry().topLeft()
        elif event.button() == Qt.RightButton:
            menu = QMenu(self)
            a_toggle = menu.addAction("开始 / 暂停监测")
            a_toggle.triggered.connect(self.toggle_monitoring_requested.emit)
            a_crops = menu.addAction("切换实景裁剪显示")
            a_crops.triggered.connect(lambda: self._toggle_crops_menu())
            a_dismiss = menu.addAction("关闭当前提醒")
            a_dismiss.triggered.connect(self.dismiss_alerts_requested.emit)
            menu.addSeparator()
            a_restore = menu.addAction("显示主界面")
            a_restore.triggered.connect(self.restore_requested.emit)
            a_hide = menu.addAction("隐藏悬浮状态窗")
            a_hide.triggered.connect(self.hide_requested.emit)
            menu.addSeparator()
            a_quit = menu.addAction("退出程序")
            a_quit.triggered.connect(self.quit_requested.emit)
            menu.exec_(event.globalPos())

    def _toggle_crops_menu(self) -> None:
        self.set_show_live_crops(not self._show_live_crops)
        self.live_crops_toggled.emit(self._show_live_crops)

    def mouseMoveEvent(self, event) -> None:  # type: ignore[override]
        if self._drag_offset is not None and (event.buttons() & Qt.LeftButton):
            self.move(event.globalPos() - self._drag_offset)

    def mouseReleaseEvent(self, event) -> None:  # type: ignore[override]
        if self._drag_offset is not None:
            self._drag_offset = None
            pos = self.pos()
            self.position_changed.emit(pos.x(), pos.y())

    def mouseDoubleClickEvent(self, event) -> None:  # type: ignore[override]
        pos = event.pos()
        if not self._btn_crops_rect.contains(pos) and not self._btn_main_rect.contains(pos):
            self.restore_requested.emit()
