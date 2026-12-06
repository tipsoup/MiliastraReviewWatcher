"""Dashboard page: target window, page lock, 3 live-crop row cards, unambiguous alert chips, live preview."""

from __future__ import annotations

import datetime
from typing import Optional

from PyQt5.QtCore import Qt, pyqtSignal
from PyQt5.QtGui import QImage
from PyQt5.QtWidgets import (
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from ...core.config import AppConfig
from ...core.models import FrameAnalysis, ROW_KEYS, ROW_LABELS, SessionStats, StateMachineOutput
from ...infra.window_capture import WindowInfo
from ..widgets.preview_canvas import PreviewCanvas
from ..widgets.status_card import RowStatusCard
from ..widgets.toggle_switch import ToggleSwitch


class DashboardPage(QWidget):
    toggle_monitoring_clicked = pyqtSignal()
    reset_baseline_clicked = pyqtSignal()
    dismiss_alerts_clicked = pyqtSignal()
    test_screenshot_clicked = pyqtSignal()
    screenshot_dropped = pyqtSignal(str)
    refresh_windows_clicked = pyqtSignal()
    window_selected = pyqtSignal(int)
    quick_toggle_changed = pyqtSignal()
    elevate_requested = pyqtSignal()

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 14)
        root.setSpacing(12)

        # Target window & page lock surface card
        top_card = QFrame()
        self.top_card = top_card
        top_card.setObjectName("Card")
        top_card.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        tv = QVBoxLayout(top_card)
        tv.setContentsMargins(14, 12, 14, 12)
        tv.setSpacing(10)

        hdr_line = QHBoxLayout()
        hdr_title = QLabel("目标窗口与页面锁定")
        hdr_title.setObjectName("CardHeader")
        self.cap_chip = QLabel("● 等待采样")
        self.cap_chip.setStyleSheet(
            "background-color: #1E243E; color: #95A2D0; border-radius: 9px; "
            "padding: 2px 9px; font-size: 11px; font-weight: bold;"
        )
        self.telemetry_lbl = QLabel("")
        self.telemetry_lbl.setObjectName("CardSub")
        hdr_line.addWidget(hdr_title)
        hdr_line.addSpacing(8)
        hdr_line.addWidget(self.cap_chip)
        hdr_line.addStretch(1)
        hdr_line.addWidget(self.telemetry_lbl)
        tv.addLayout(hdr_line)

        w_row = QHBoxLayout()
        w_row.setSpacing(8)
        self.win_combo = QComboBox()
        self.win_combo.setMinimumHeight(34)
        self.win_combo.currentIndexChanged.connect(self._emit_win)
        self.refresh_btn = QPushButton("刷新窗口")
        self.refresh_btn.setMinimumHeight(34)
        self.refresh_btn.setMinimumWidth(92)
        self.refresh_btn.clicked.connect(self.refresh_windows_clicked.emit)

        self.hud_btn = QPushButton("⊞ 悬浮状态窗")
        self.hud_btn.setCheckable(True)
        self.hud_btn.setMinimumHeight(34)
        self.hud_btn.setMinimumWidth(122)
        self.hud_btn.setCursor(Qt.PointingHandCursor)
        self.hud_btn.toggled.connect(self._on_hud_btn_toggled)

        w_row.addWidget(self.win_combo, 1)
        w_row.addWidget(self.refresh_btn)
        w_row.addWidget(self.hud_btn)
        tv.addLayout(w_row)

        info_row = QHBoxLayout()
        self.page_lbl = QLabel("页面：等待画面…")
        self.page_lbl.setStyleSheet("font-weight: bold; font-size: 13px; color: #DCE4FF; background: transparent;")
        self.conn_lbl = QLabel("状态：待机中")
        self.conn_lbl.setStyleSheet("color: #95A2D0; font-size: 12px; background: transparent;")
        info_row.addWidget(self.page_lbl, 1)
        info_row.addWidget(self.conn_lbl)
        tv.addLayout(info_row)

        self.elevation_bar = QFrame()
        self.elevation_bar.setStyleSheet(
            "QFrame { background-color: rgba(240, 182, 99, 0.14); "
            "border: 1px solid rgba(240, 182, 99, 0.45); border-radius: 8px; }"
        )
        eb_row = QHBoxLayout(self.elevation_bar)
        eb_row.setContentsMargins(10, 6, 10, 6)
        eb_row.setSpacing(10)
        eb_lbl = QLabel("⚡ 《原神》为管理员权限：当前普通权限无法穿透 Edge 等遮挡窗口")
        eb_lbl.setStyleSheet("color: #F7CA79; font-size: 12px; font-weight: 600; background: transparent;")
        eb_lbl.setWordWrap(True)
        self.elevate_btn = QPushButton("以管理员权限重启（解锁穿透遮挡）")
        self.elevate_btn.setCursor(Qt.PointingHandCursor)
        self.elevate_btn.setMinimumHeight(28)
        self.elevate_btn.setStyleSheet(
            "QPushButton { background-color: #E29B3B; color: #111524; border: none; "
            "border-radius: 6px; padding: 4px 12px; font-size: 12px; font-weight: bold; }"
            "QPushButton:hover { background-color: #F3AE4E; }"
        )
        self.elevate_btn.clicked.connect(self.elevate_requested.emit)
        eb_row.addWidget(eb_lbl, 1)
        eb_row.addWidget(self.elevate_btn)
        self.elevation_bar.setVisible(False)
        tv.addWidget(self.elevation_bar)

        root.addWidget(top_card)

        # Middle split: 3 live-crop RowStatusCards (left) + Live Preview (right)
        mid = QHBoxLayout()
        mid.setSpacing(12)

        self.cards_container = QWidget()
        self.cards_container.setStyleSheet("background: transparent;")
        cards_col = QVBoxLayout(self.cards_container)
        cards_col.setContentsMargins(0, 0, 0, 0)
        cards_col.setSpacing(9)
        self.row_cards: dict[str, RowStatusCard] = {}
        for key in ROW_KEYS:
            card = RowStatusCard(ROW_LABELS[key])
            self.row_cards[key] = card
            cards_col.addWidget(card)
        cards_col.addStretch(1)
        mid.addWidget(self.cards_container, 6)

        self.preview_canvas = PreviewCanvas()
        self.preview_canvas.file_dropped.connect(self.screenshot_dropped.emit)
        mid.addWidget(self.preview_canvas, 5)
        root.addLayout(mid, 1)

        # Unambiguous Alert Channel Chip Strip
        strip = QFrame()
        self.alert_strip = strip
        strip.setObjectName("Card")
        strip.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        sl = QHBoxLayout(strip)
        sl.setContentsMargins(14, 9, 14, 9)
        sl.setSpacing(10)
        q_lbl = QLabel("过审自动触发：")
        q_lbl.setObjectName("CardHeader")
        sl.addWidget(q_lbl)

        self._chips: list[tuple[QFrame, ToggleSwitch]] = []
        self.qt_sound = self._make_chip_toggle(sl, "播放音效")
        self.qt_marquee = self._make_chip_toggle(sl, "滚动字幕")
        self.qt_image = self._make_chip_toggle(sl, "全屏图片")
        self.qt_webhook = self._make_chip_toggle(sl, "远程推送")
        sl.addStretch(1)
        root.addWidget(strip)

        # Primary action bar
        actions = QHBoxLayout()
        actions.setSpacing(10)
        self.start_btn = QPushButton("开始挂机监测  (Ctrl+M)")
        self.start_btn.setObjectName("PrimaryBtn")
        self.start_btn.clicked.connect(self.toggle_monitoring_clicked.emit)

        self.reset_btn = QPushButton("重置基线")
        self.reset_btn.clicked.connect(self.reset_baseline_clicked.emit)

        self.dismiss_btn = QPushButton("关闭当前提醒  (Esc)")
        self.dismiss_btn.clicked.connect(self.dismiss_alerts_clicked.emit)

        self.sample_btn = QPushButton("导入截图测试")
        self.sample_btn.clicked.connect(self.test_screenshot_clicked.emit)

        actions.addWidget(self.start_btn, 2)
        actions.addWidget(self.reset_btn)
        actions.addWidget(self.dismiss_btn)
        actions.addWidget(self.sample_btn)
        root.addLayout(actions)

    def _make_chip_toggle(self, layout: QHBoxLayout, label: str) -> ToggleSwitch:
        chip = QFrame()
        chip.setObjectName("ToggleChip")
        chip.setProperty("active", False)
        cl = QHBoxLayout(chip)
        cl.setContentsMargins(10, 5, 8, 5)
        cl.setSpacing(8)

        lbl = QLabel(label)
        lbl.setStyleSheet("color: #D7E0FF; font-weight: 600; font-size: 12px; background: transparent;")
        sw = ToggleSwitch()
        sw.toggled.connect(lambda checked, c=chip: self._on_chip_toggled(c, checked))

        cl.addWidget(lbl)
        cl.addWidget(sw)
        layout.addWidget(chip)
        self._chips.append((chip, sw))
        return sw

    def _on_chip_toggled(self, chip: QFrame, checked: bool) -> None:
        chip.setProperty("active", checked)
        chip.style().unpolish(chip)
        chip.style().polish(chip)
        self.quick_toggle_changed.emit()

    def _on_hud_btn_toggled(self, checked: bool) -> None:
        self._style_hud_btn(checked)
        self.quick_toggle_changed.emit()

    def _style_hud_btn(self, checked: bool) -> None:
        if checked:
            self.hud_btn.setStyleSheet(
                "background-color: rgba(45, 130, 82, 0.25); color: #9DE85C; "
                "border: 1px solid rgba(157, 232, 92, 0.45);"
            )
        else:
            self.hud_btn.setStyleSheet("")

    def _emit_win(self) -> None:
        self.window_selected.emit(int(self.win_combo.currentData() or 0))

    def set_windows(self, windows: list[WindowInfo]) -> None:
        self.win_combo.blockSignals(True)
        self.win_combo.clear()
        if not windows:
            self.win_combo.addItem("未检测到目标窗口（启动游戏后可点击刷新）", 0)
            self.conn_lbl.setText("状态：等待目标窗口")
        else:
            for w in windows:
                self.win_combo.addItem(w.display_label(), w.hwnd)
            self.conn_lbl.setText(f"状态：已发现 {len(windows)} 个匹配窗口")
        self.win_combo.blockSignals(False)
        self._emit_win()

    def load_quick_toggles(self, cfg: AppConfig) -> None:
        pairs = (
            (self.qt_sound, cfg.sound.enabled),
            (self.qt_marquee, cfg.marquee.enabled),
            (self.qt_image, cfg.image_overlay.enabled),
            (self.qt_webhook, cfg.webhook.enabled),
        )
        for chip, sw in self._chips:
            for target_sw, val in pairs:
                if sw is target_sw:
                    sw.blockSignals(True)
                    sw.setChecked(val)
                    sw.blockSignals(False)
                    chip.setProperty("active", val)
                    chip.style().unpolish(chip)
                    chip.style().polish(chip)

        self.hud_btn.blockSignals(True)
        self.hud_btn.setChecked(cfg.hud.enabled)
        self._style_hud_btn(cfg.hud.enabled)
        self.hud_btn.blockSignals(False)

    def set_elevation_banner_visible(self, visible: bool) -> None:
        self.elevation_bar.setVisible(bool(visible))

    def set_monitoring_active(self, active: bool) -> None:
        if active:
            self.start_btn.setText("暂停监测  (Ctrl+M)")
            self.start_btn.setObjectName("StopBtn")
        else:
            self.start_btn.setText("开始挂机监测  (Ctrl+M)")
            self.start_btn.setObjectName("PrimaryBtn")
        self.start_btn.style().unpolish(self.start_btn)
        self.start_btn.style().polish(self.start_btn)

    def update_frame(
        self,
        analysis: Optional[FrameAnalysis],
        sm_out: Optional[StateMachineOutput],
        qimg: Optional[QImage],
        row_crops: Optional[dict[str, QImage]],
        stats: Optional[SessionStats],
        status_msg: str,
    ) -> None:
        self.conn_lbl.setText(f"状态：{status_msg}")
        now_s = datetime.datetime.now().strftime("%H:%M:%S")
        if "WGC 穿透直采" in status_msg:
            self.cap_chip.setText(f"● WGC 穿透直采（无视遮挡）· {now_s}")
            self.cap_chip.setStyleSheet(
                "background-color: rgba(45, 160, 130, 0.25); color: #64F2C8; "
                "border: 1px solid rgba(100, 242, 200, 0.45); border-radius: 9px; "
                "padding: 2px 9px; font-size: 11px; font-weight: bold;"
            )
        elif "虚拟桌面直采" in status_msg:
            self.cap_chip.setText(f"● 虚拟桌面后台直采 · {now_s}")
            self.cap_chip.setStyleSheet(
                "background-color: rgba(45, 145, 138, 0.24); color: #64E8D4; "
                "border: 1px solid rgba(100, 232, 212, 0.42); border-radius: 9px; "
                "padding: 2px 9px; font-size: 11px; font-weight: bold;"
            )
        elif "窗口直采" in status_msg:
            self.cap_chip.setText(f"● 窗口直采（无视遮挡）· {now_s}")
            self.cap_chip.setStyleSheet(
                "background-color: rgba(45, 130, 82, 0.22); color: #9DE85C; "
                "border: 1px solid rgba(157, 232, 92, 0.38); border-radius: 9px; "
                "padding: 2px 9px; font-size: 11px; font-weight: bold;"
            )
        elif "屏幕捕获" in status_msg:
            self.cap_chip.setText(f"● 屏幕捕获 · {now_s}")
            self.cap_chip.setStyleSheet(
                "background-color: rgba(70, 120, 210, 0.22); color: #8AB4FF; "
                "border: 1px solid rgba(138, 180, 255, 0.38); border-radius: 9px; "
                "padding: 2px 9px; font-size: 11px; font-weight: bold;"
            )
        elif "离线" in status_msg:
            self.cap_chip.setText(f"● 离线截图测试 · {now_s}")
            self.cap_chip.setStyleSheet(
                "background-color: rgba(150, 120, 220, 0.22); color: #C5A8FF; "
                "border: 1px solid rgba(197, 168, 255, 0.38); border-radius: 9px; "
                "padding: 2px 9px; font-size: 11px; font-weight: bold;"
            )

        if stats is not None and stats.frames_captured > 0:
            self.telemetry_lbl.setText(
                f"已检测 {stats.frames_captured} 帧 · OCR {stats.ocr_calls} 次 · 已提醒 {stats.alerts_fired} 次"
            )

        if qimg is not None:
            meta = ""
            if analysis is not None:
                snap = "边框已吸附" if analysis.snapped_to_borders else "比例定位"
                meta = f"{analysis.tab_detected} · {snap}"
            self.preview_canvas.set_frame(qimg, meta=meta)

        if analysis is None:
            return

        if analysis.is_uploaded_page:
            stage = f" · 奇域：{analysis.stage_name}" if analysis.stage_name else ""
            pub = " · [发布按钮就绪]" if analysis.publish_button_visible else ""
            self.page_lbl.setText(f"页面：已上传页签 ✓{stage}{pub}")
            self.page_lbl.setStyleSheet("font-weight: bold; font-size: 13px; color: #9DE85C; background: transparent;")
        else:
            self.page_lbl.setText(f"页面：{analysis.notes}")
            self.page_lbl.setStyleSheet("font-weight: bold; font-size: 13px; color: #F0B663; background: transparent;")

        seen_map = sm_out.seen_reviewing if sm_out else {}
        started_map = sm_out.reviewing_started_at if sm_out else {}
        crops = row_crops or {}
        for key, card in self.row_cards.items():
            rr = analysis.rows.get(key)
            if rr is not None:
                card.update_state(
                    rr.status,
                    rr.confidence,
                    rr.ocr_text,
                    bool(seen_map.get(key, False)),
                    started_map.get(key),
                    crops.get(key),
                )
