"""Monitor settings, capture-mode selector, and ROI fine-calibration page."""

from __future__ import annotations

from typing import Optional

from PyQt5.QtCore import Qt, pyqtSignal
from PyQt5.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QSlider,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from ...core.config import AppConfig
from ...vision.multilang import GAME_LANGUAGE_OPTIONS


class SettingsPage(QWidget):
    save_requested = pyqtSignal()
    replay_onboarding_requested = pyqtSignal()

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        container = QWidget()
        root = QVBoxLayout(container)
        root.setContentsMargins(16, 14, 16, 14)
        root.setSpacing(12)

        # Card 1: Capture & Detection Strategy
        mon_card = QFrame()
        mon_card.setObjectName("Card")
        mv = QVBoxLayout(mon_card)
        mv.setContentsMargins(16, 14, 16, 14)
        mv.setSpacing(10)

        m_hdr = QLabel("画面捕获与检测策略")
        m_hdr.setObjectName("CardHeader")
        mv.addWidget(m_hdr)

        mf = QFormLayout()
        mf.setFieldGrowthPolicy(QFormLayout.ExpandingFieldsGrow)
        mf.setLabelAlignment(Qt.AlignVCenter | Qt.AlignRight)
        mf.setSpacing(10)

        self.capture_mode_combo = QComboBox()
        self.capture_mode_combo.addItem("自动（优先 WGC 穿透遮挡 → PrintWindow → 屏幕捕获）", "auto")
        self.capture_mode_combo.addItem("仅 WGC 现代穿透直采（推荐管理员运行）", "wgc")
        self.capture_mode_combo.addItem("仅 PrintWindow 窗口直采", "window_isolated")
        self.capture_mode_combo.addItem("仅屏幕捕获（ImageGrab，适合副屏/无遮挡）", "screen")
        mf.addRow("画面捕获模式:", self.capture_mode_combo)

        self.game_lang_combo = QComboBox()
        for code, label in GAME_LANGUAGE_OPTIONS:
            self.game_lang_combo.addItem(label, code)
        mf.addRow("游戏客户端语言:", self.game_lang_combo)

        self.poll_spin = QDoubleSpinBox()
        self.poll_spin.setRange(1.0, 60.0)
        self.poll_spin.setSingleStep(0.5)
        self.poll_spin.setSuffix(" 秒")
        mf.addRow("检测间隔:", self.poll_spin)

        self.debounce_spin = QSpinBox()
        self.debounce_spin.setRange(1, 5)
        self.debounce_spin.setSuffix(" 帧")
        mf.addRow("连续确认帧数:", self.debounce_spin)

        self.trigger_combo = QComboBox()
        self.trigger_combo.addItem("审核中 → 审核通过 时提醒（推荐）", "transition")
        self.trigger_combo.addItem("全部审核中项均通过时提醒", "all_passed")
        self.trigger_combo.addItem("画面中任意项为审核通过即提醒", "any_approved")
        mf.addRow("触发时机:", self.trigger_combo)

        self.close_action_combo = QComboBox()
        self.close_action_combo.addItem("最小化到任务栏（保留任务栏图标）[推荐]", "minimize_taskbar")
        self.close_action_combo.addItem("直接退出程序", "exit")
        self.close_action_combo.addItem("隐藏到系统托盘（不占任务栏）", "hide_tray")
        mf.addRow("关闭按钮行为:", self.close_action_combo)

        self.exclude_self_chk = QCheckBox("仅在回退到「屏幕捕获」时隐藏本程序（WGC 模式下允许 QQ/微信正常截屏）[推荐]")
        self.use_ocr_chk = QCheckBox("启用 Windows 本地多语言 OCR 辅助校验（推荐）")
        self.cleared_chk = QCheckBox("当「审核中」变为无标记时也提示状态已结束")
        self.rejected_chk = QCheckBox("检测到「审核未通过」时发出提醒")
        self.stage_guard_chk = QCheckBox("切换选中奇域时自动重置基线（防止误报）")
        self.preview_chk = QCheckBox("在仪表盘显示实时识别框缩略图")
        self.autostart_chk = QCheckBox("启动程序后自动开始挂机监测")

        for chk in (
            self.exclude_self_chk,
            self.use_ocr_chk,
            self.cleared_chk,
            self.rejected_chk,
            self.stage_guard_chk,
            self.preview_chk,
            self.autostart_chk,
        ):
            mf.addRow(chk)

        self.ocr_langs_lbl = QLabel("系统 OCR 语言包：启用本地 OCR 后自动检测（其余语种默认由全语种视觉引擎识别）")
        self.ocr_langs_lbl.setObjectName("CardSub")
        self.ocr_langs_lbl.setWordWrap(True)
        mf.addRow(self.ocr_langs_lbl)

        mv.addLayout(mf)
        root.addWidget(mon_card)

        # Card 2: ROI Fine Calibration
        roi_card = QFrame()
        roi_card.setObjectName("Card")
        rv = QVBoxLayout(roi_card)
        rv.setContentsMargins(16, 14, 16, 14)
        rv.setSpacing(10)

        r_hdr = QLabel("识别区域微调校准")
        r_hdr.setObjectName("CardHeader")
        r_sub = QLabel("常规 16:9 / 21:9 屏幕无需修改，保持默认 0 即可")
        r_sub.setObjectName("CardSub")
        rv.addWidget(r_hdr)
        rv.addWidget(r_sub)

        rf = QFormLayout()
        rf.setFieldGrowthPolicy(QFormLayout.ExpandingFieldsGrow)
        rf.setLabelAlignment(Qt.AlignVCenter | Qt.AlignRight)
        rf.setSpacing(10)

        self.x_off_slider, self.x_off_lbl = self._make_slider(-80, 80, 0, "%", 10.0)
        self.y_off_slider, self.y_off_lbl = self._make_slider(-80, 80, 0, "%", 10.0)
        self.h_scale_slider, self.h_scale_lbl = self._make_slider(85, 115, 100, "%", 1.0)

        rf.addRow("水平偏移 (X):", self._wrap_slider(self.x_off_slider, self.x_off_lbl))
        rf.addRow("垂直偏移 (Y):", self._wrap_slider(self.y_off_slider, self.y_off_lbl))
        rf.addRow("行框高度缩放:", self._wrap_slider(self.h_scale_slider, self.h_scale_lbl))

        reset_roi = QPushButton("恢复默认校准")
        reset_roi.clicked.connect(self._reset_roi)
        rf.addRow(reset_roi)
        rv.addLayout(rf)
        root.addWidget(roi_card)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(10)
        save_btn = QPushButton("保存监测与校准设置")
        save_btn.setObjectName("PrimaryBtn")
        save_btn.clicked.connect(self.save_requested.emit)
        replay_btn = QPushButton("重新打开新手引导教程")
        replay_btn.setCursor(Qt.PointingHandCursor)
        replay_btn.clicked.connect(self.replay_onboarding_requested.emit)
        btn_row.addWidget(save_btn, 2)
        btn_row.addWidget(replay_btn, 1)
        root.addLayout(btn_row)
        root.addStretch(1)

        scroll.setWidget(container)
        outer.addWidget(scroll)

    @staticmethod
    def _make_slider(lo: int, hi: int, val: int, suffix: str, div: float) -> tuple[QSlider, QLabel]:
        sl = QSlider(Qt.Horizontal)
        sl.setRange(lo, hi)
        sl.setValue(val)
        lbl = QLabel(f"{val / div:.1f}{suffix}" if div != 1.0 else f"{val}{suffix}")
        lbl.setMinimumWidth(56)
        sl.valueChanged.connect(
            lambda v: lbl.setText(f"{v / div:.1f}{suffix}" if div != 1.0 else f"{v}{suffix}")
        )
        return sl, lbl

    @staticmethod
    def _wrap_slider(sl: QSlider, lbl: QLabel) -> QWidget:
        w = QWidget()
        w.setStyleSheet("background: transparent;")
        h = QHBoxLayout(w)
        h.setContentsMargins(0, 0, 0, 0)
        h.addWidget(sl, 1)
        h.addWidget(lbl)
        return w

    def _reset_roi(self) -> None:
        self.x_off_slider.setValue(0)
        self.y_off_slider.setValue(0)
        self.h_scale_slider.setValue(100)

    def set_detected_ocr_languages(self, langs: list[str]) -> None:
        if langs:
            self.ocr_langs_lbl.setText(
                f"系统已安装 WinRT OCR 语言包：{', '.join(langs)}（其余语种自动使用全语种视觉引擎）"
            )
        else:
            self.ocr_langs_lbl.setText("系统未检测到额外 WinRT OCR 语言包，将使用全语种视觉引擎识别")

    def load_config(self, cfg: AppConfig) -> None:
        m = cfg.monitor
        idx = self.capture_mode_combo.findData(m.capture_mode)
        if idx >= 0:
            self.capture_mode_combo.setCurrentIndex(idx)
        idx = self.game_lang_combo.findData(m.game_language)
        if idx >= 0:
            self.game_lang_combo.setCurrentIndex(idx)
        self.poll_spin.setValue(m.poll_interval_sec)
        self.debounce_spin.setValue(m.debounce_frames)
        idx = self.trigger_combo.findData(m.trigger_mode)
        if idx >= 0:
            self.trigger_combo.setCurrentIndex(idx)
        idx = self.close_action_combo.findData(m.close_action)
        if idx >= 0:
            self.close_action_combo.setCurrentIndex(idx)
        self.exclude_self_chk.setChecked(m.exclude_self_from_capture)
        self.use_ocr_chk.setChecked(m.use_ocr)
        self.cleared_chk.setChecked(m.alert_on_reviewing_cleared)
        self.rejected_chk.setChecked(m.alert_on_rejected)
        self.stage_guard_chk.setChecked(m.reset_on_stage_switch)
        self.preview_chk.setChecked(m.show_preview_thumbnail)
        self.autostart_chk.setChecked(m.auto_start_monitoring)

        self.x_off_slider.setValue(int(round(cfg.roi.x_offset_ratio * 1000)))
        self.y_off_slider.setValue(int(round(cfg.roi.y_offset_ratio * 1000)))
        self.h_scale_slider.setValue(int(round(cfg.roi.row_height_scale * 100)))

    def apply_to_config(self, cfg: AppConfig) -> None:
        cfg.monitor.capture_mode = str(self.capture_mode_combo.currentData() or "auto")
        cfg.monitor.game_language = str(self.game_lang_combo.currentData() or "auto")
        cfg.monitor.poll_interval_sec = self.poll_spin.value()
        cfg.monitor.debounce_frames = self.debounce_spin.value()
        cfg.monitor.trigger_mode = str(self.trigger_combo.currentData() or "transition")
        cfg.monitor.close_action = str(self.close_action_combo.currentData() or "minimize_taskbar")
        cfg.monitor.close_to_tray = cfg.monitor.close_action == "hide_tray"
        cfg.monitor.exclude_self_from_capture = self.exclude_self_chk.isChecked()
        cfg.monitor.use_ocr = self.use_ocr_chk.isChecked()
        cfg.monitor.alert_on_reviewing_cleared = self.cleared_chk.isChecked()
        cfg.monitor.alert_on_rejected = self.rejected_chk.isChecked()
        cfg.monitor.reset_on_stage_switch = self.stage_guard_chk.isChecked()
        cfg.monitor.show_preview_thumbnail = self.preview_chk.isChecked()
        cfg.monitor.auto_start_monitoring = self.autostart_chk.isChecked()

        cfg.roi.x_offset_ratio = self.x_off_slider.value() / 1000.0
        cfg.roi.y_offset_ratio = self.y_off_slider.value() / 1000.0
        cfg.roi.row_height_scale = self.h_scale_slider.value() / 100.0
