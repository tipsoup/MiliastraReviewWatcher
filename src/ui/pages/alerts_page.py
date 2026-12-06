"""Alert Studio page using modern borderless surface cards."""

from __future__ import annotations

from pathlib import Path
from typing import Optional

from PyQt5.QtCore import Qt, pyqtSignal
from PyQt5.QtGui import QColor, QPixmap
from PyQt5.QtWidgets import (
    QApplication,
    QCheckBox,
    QColorDialog,
    QComboBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSlider,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from ...alerts.sound_alert import SOUND_PRESETS
from ...alerts.webhook_alert import WEBHOOK_PROVIDERS
from ...core.config import AppConfig
from ..widgets.toggle_switch import ToggleSwitch


def _make_card(title: str, subtitle: str = "") -> tuple[QFrame, QFormLayout]:
    card = QFrame()
    card.setObjectName("Card")
    v = QVBoxLayout(card)
    v.setContentsMargins(16, 14, 16, 14)
    v.setSpacing(10)

    hdr = QLabel(title)
    hdr.setObjectName("CardHeader")
    v.addWidget(hdr)
    if subtitle:
        sub = QLabel(subtitle)
        sub.setObjectName("CardSub")
        v.addWidget(sub)

    form = QFormLayout()
    form.setFieldGrowthPolicy(QFormLayout.ExpandingFieldsGrow)
    form.setLabelAlignment(Qt.AlignVCenter | Qt.AlignRight)
    form.setSpacing(10)
    v.addLayout(form)
    return card, form


class AlertsPage(QWidget):
    save_requested = pyqtSignal()
    test_sound_requested = pyqtSignal()
    test_image_requested = pyqtSignal()
    test_marquee_requested = pyqtSignal()
    test_webhook_requested = pyqtSignal()
    test_all_requested = pyqtSignal()

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        container = QWidget()
        layout = QVBoxLayout(container)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(12)

        # 1. Sound
        sound_card, sf = _make_card("1. 电脑播放音效", "支持内置三款和弦音效、独立未通过警示音及自定义音频")
        self.sound_sw = ToggleSwitch()
        sf.addRow("启用音效提醒:", self.sound_sw)

        self.sound_preset_combo = QComboBox()
        for pid in ("celestial", "triumph", "crystal"):
            self.sound_preset_combo.addItem(SOUND_PRESETS[pid][0], pid)
        sf.addRow("内置提示音:", self.sound_preset_combo)

        self.sound_builtin_chk = QCheckBox("优先使用内置提示音（取消勾选则播放下方自定义音频）")
        sf.addRow(self.sound_builtin_chk)

        self.sound_rejected_chk = QCheckBox("「审核未通过」时自动切换为低音警示音")
        sf.addRow(self.sound_rejected_chk)

        s_path_row = QHBoxLayout()
        self.sound_path_edit = QLineEdit()
        self.sound_path_edit.setPlaceholderText("支持 .wav / .mp3 / .ogg / .flac")
        s_browse = QPushButton("选择音频")
        s_browse.clicked.connect(self._browse_sound)
        s_path_row.addWidget(self.sound_path_edit, 1)
        s_path_row.addWidget(s_browse)
        sf.addRow("自定义音频:", s_path_row)

        vol_row = QHBoxLayout()
        self.sound_vol_slider = QSlider(Qt.Horizontal)
        self.sound_vol_slider.setRange(0, 100)
        self.sound_vol_lbl = QLabel("85%")
        self.sound_vol_slider.valueChanged.connect(lambda v: self.sound_vol_lbl.setText(f"{v}%"))
        vol_row.addWidget(self.sound_vol_slider, 1)
        vol_row.addWidget(self.sound_vol_lbl)
        sf.addRow("音量:", vol_row)

        self.sound_repeat_spin = QSpinBox()
        self.sound_repeat_spin.setRange(1, 20)
        self.sound_repeat_spin.setSuffix(" 次")
        sf.addRow("重复播放:", self.sound_repeat_spin)

        btn_s = QPushButton("试听当前音效")
        btn_s.clicked.connect(self.test_sound_requested.emit)
        sf.addRow(btn_s)
        layout.addWidget(sound_card)

        # 2. Fullscreen image
        img_card, imf = _make_card("2. 全屏图片 / GIF 提醒", "点击图片或按 ESC 仅关闭提示，绝不触碰游戏")
        self.img_sw = ToggleSwitch()
        imf.addRow("启用全屏图片:", self.img_sw)

        i_path_row = QHBoxLayout()
        self.img_path_edit = QLineEdit()
        self.img_path_edit.setPlaceholderText("留空则显示内置精致提示横幅（支持 .png/.jpg/.gif）")
        self.img_path_edit.textChanged.connect(self._update_img_thumb)
        i_browse = QPushButton("选择图片")
        i_browse.clicked.connect(self._browse_image)
        i_path_row.addWidget(self.img_path_edit, 1)
        i_path_row.addWidget(i_browse)
        imf.addRow("图片路径:", i_path_row)

        self.img_thumb = QLabel("未选择自定义图片（将使用内置横幅）")
        self.img_thumb.setAlignment(Qt.AlignCenter)
        self.img_thumb.setFixedHeight(68)
        self.img_thumb.setStyleSheet("background-color: #111423; border-radius: 8px; color: #7582B0; font-size: 11px;")
        imf.addRow("图片预览:", self.img_thumb)

        self.img_mode_combo = QComboBox()
        self.img_mode_combo.addItem("完整居中适配 (Contain)", "contain")
        self.img_mode_combo.addItem("铺满全屏裁剪 (Cover)", "cover")
        imf.addRow("缩放模式:", self.img_mode_combo)

        self.img_auto_close_spin = QSpinBox()
        self.img_auto_close_spin.setRange(0, 600)
        self.img_auto_close_spin.setSuffix(" 秒（0 = 仅手动关闭）")
        imf.addRow("自动关闭:", self.img_auto_close_spin)

        self.img_monitor_combo = QComboBox()
        self._populate_monitors(self.img_monitor_combo)
        imf.addRow("显示屏幕:", self.img_monitor_combo)

        btn_i = QPushButton("预览全屏图片")
        btn_i.clicked.connect(self.test_image_requested.emit)
        imf.addRow(btn_i)
        layout.addWidget(img_card)

        # 3. Scrolling Marquee
        mq_card, mqf = _make_card("3. 屏幕滚动字幕", "自动匹配显示器最高刷新率（如 165Hz），HiDPI 预渲染文字丝滑滚动且鼠标穿透")
        self.mq_sw = ToggleSwitch()
        mqf.addRow("启用滚动字幕:", self.mq_sw)

        self.mq_text_edit = QLineEdit()
        mqf.addRow("字幕模板 ({stage}/{items}):", self.mq_text_edit)

        self.mq_pos_combo = QComboBox()
        self.mq_pos_combo.addItem("屏幕顶部", "top")
        self.mq_pos_combo.addItem("屏幕中央", "middle")
        self.mq_pos_combo.addItem("屏幕底部", "bottom")
        mqf.addRow("显示位置:", self.mq_pos_combo)

        self.mq_fps_combo = QComboBox()
        max_hz = self._detect_max_refresh_hz()
        self.mq_fps_combo.addItem(f"自动匹配屏幕最高刷新率 (当前 {max_hz} Hz)", "native")
        self.mq_fps_combo.addItem("锁定 120 FPS", "120")
        self.mq_fps_combo.addItem("锁定 60 FPS", "60")
        mqf.addRow("滚动帧率:", self.mq_fps_combo)

        self.mq_font_spin = QSpinBox()
        self.mq_font_spin.setRange(16, 120)
        self.mq_font_spin.setSuffix(" px")
        mqf.addRow("字体大小:", self.mq_font_spin)

        col_row = QHBoxLayout()
        self.mq_color_edit = QLineEdit()
        pick_btn = QPushButton("选色")
        pick_btn.clicked.connect(self._pick_marquee_color)
        col_row.addWidget(self.mq_color_edit, 1)
        col_row.addWidget(pick_btn)
        mqf.addRow("文字颜色:", col_row)

        self.mq_speed_spin = QSpinBox()
        self.mq_speed_spin.setRange(40, 1000)
        self.mq_speed_spin.setSuffix(" px/s")
        mqf.addRow("滚动速度:", self.mq_speed_spin)

        self.mq_repeat_spin = QSpinBox()
        self.mq_repeat_spin.setRange(1, 20)
        self.mq_repeat_spin.setSuffix(" 遍")
        mqf.addRow("滚动遍数:", self.mq_repeat_spin)

        self.mq_monitor_combo = QComboBox()
        self._populate_monitors(self.mq_monitor_combo)
        mqf.addRow("显示屏幕:", self.mq_monitor_combo)

        btn_m = QPushButton("预览滚动字幕")
        btn_m.clicked.connect(self.test_marquee_requested.emit)
        mqf.addRow(btn_m)
        layout.addWidget(mq_card)

        # 4. Webhook Push
        wh_card, whf = _make_card("4. 手机 / 群聊 Webhook 推送", "支持飞书/钉钉加签密钥校验与接口返回码验证，挂机离桌秒收通知")
        self.wh_sw = ToggleSwitch()
        whf.addRow("启用远程推送:", self.wh_sw)

        self.wh_provider_combo = QComboBox()
        for pid, (label, _) in WEBHOOK_PROVIDERS.items():
            self.wh_provider_combo.addItem(label, pid)
        self.wh_provider_combo.currentIndexChanged.connect(self._update_wh_placeholder)
        whf.addRow("推送通道:", self.wh_provider_combo)

        self.wh_url_edit = QLineEdit()
        whf.addRow("Webhook URL:", self.wh_url_edit)

        self.wh_secret_edit = QLineEdit()
        self.wh_secret_edit.setEchoMode(QLineEdit.PasswordEchoOnEdit)
        self.wh_secret_edit.setPlaceholderText("可选：飞书 / 钉钉开启签名校验时填写")
        whf.addRow("加签密钥 (Secret):", self.wh_secret_edit)

        self.wh_title_edit = QLineEdit()
        whf.addRow("消息标题:", self.wh_title_edit)

        wh_test_row = QHBoxLayout()
        self.wh_test_btn = QPushButton("发送测试推送")
        self.wh_test_btn.clicked.connect(self.test_webhook_requested.emit)
        self.wh_status_lbl = QLabel("")
        self.wh_status_lbl.setStyleSheet("color: #9AA7D4; font-size: 12px; background: transparent;")
        wh_test_row.addWidget(self.wh_test_btn)
        wh_test_row.addWidget(self.wh_status_lbl, 1)
        whf.addRow("连通性测试:", wh_test_row)
        layout.addWidget(wh_card)

        # 5. Tray & Mini HUD
        sys_card, syf = _make_card("5. 系统托盘与 1:1 悬浮状态窗", "悬浮窗实时显示时间戳、三行状态与可选实景裁剪条")
        self.tray_sw = ToggleSwitch()
        self.flash_sw = ToggleSwitch()
        self.hud_sw = ToggleSwitch()
        self.hud_crops_sw = ToggleSwitch()
        syf.addRow("Windows 托盘气泡通知:", self.tray_sw)
        syf.addRow("闪烁本提示器任务栏图标:", self.flash_sw)
        syf.addRow("显示桌面置顶悬浮状态窗:", self.hud_sw)
        syf.addRow("悬浮窗内展开实景裁剪条:", self.hud_crops_sw)
        layout.addWidget(sys_card)

        # Bottom bar
        foot = QHBoxLayout()
        save_btn = QPushButton("保存全部提醒设置")
        save_btn.clicked.connect(self.save_requested.emit)
        test_all = QPushButton("测试全部已勾选提醒")
        test_all.setObjectName("PrimaryBtn")
        test_all.clicked.connect(self.test_all_requested.emit)
        foot.addWidget(save_btn)
        foot.addWidget(test_all, 1)
        layout.addLayout(foot)

        scroll.setWidget(container)
        outer.addWidget(scroll)
        self._update_wh_placeholder()

    @staticmethod
    def _detect_max_refresh_hz() -> int:
        screens = QApplication.screens()
        if not screens:
            return 60
        return max(60, int(round(max((s.refreshRate() or 60) for s in screens))))

    def _populate_monitors(self, combo: QComboBox) -> None:
        combo.clear()
        screens = QApplication.screens()
        if not screens:
            combo.addItem("主显示器 (0)", 0)
            return
        for idx, scr in enumerate(screens):
            g = scr.geometry()
            hz = int(round(scr.refreshRate() or 60))
            combo.addItem(f"显示器 {idx + 1}: {g.width()}x{g.height()} ({hz}Hz)", idx)

    def _update_wh_placeholder(self) -> None:
        pid = str(self.wh_provider_combo.currentData() or "feishu")
        _, hint = WEBHOOK_PROVIDERS.get(pid, ("", "https://..."))
        self.wh_url_edit.setPlaceholderText(hint)

    def _update_img_thumb(self) -> None:
        fp = self.img_path_edit.text().strip()
        if fp and Path(fp).is_file():
            pm = QPixmap(fp)
            if not pm.isNull():
                self.img_thumb.setPixmap(pm.scaled(260, 64, Qt.KeepAspectRatio, Qt.SmoothTransformation))
                return
        self.img_thumb.setPixmap(QPixmap())
        self.img_thumb.setText("未选择自定义图片（将使用内置横幅）")

    def _browse_sound(self) -> None:
        fp, _ = QFileDialog.getOpenFileName(self, "选择提示音", "", "Audio (*.wav *.mp3 *.ogg *.flac *.m4a)")
        if fp:
            self.sound_path_edit.setText(fp)
            self.sound_builtin_chk.setChecked(False)

    def _browse_image(self) -> None:
        fp, _ = QFileDialog.getOpenFileName(self, "选择全屏图片", "", "Images (*.png *.jpg *.jpeg *.gif *.bmp *.webp)")
        if fp:
            self.img_path_edit.setText(fp)

    def _pick_marquee_color(self) -> None:
        col = QColorDialog.getColor(QColor(self.mq_color_edit.text() or "#C8FF6B"), self)
        if col.isValid():
            self.mq_color_edit.setText(col.name())

    def set_webhook_feedback(self, ok: bool, msg: str) -> None:
        color = "#9DE85C" if ok else "#FF7878"
        self.wh_status_lbl.setText(msg)
        self.wh_status_lbl.setStyleSheet(f"color: {color}; font-size: 12px; font-weight: bold; background: transparent;")

    def load_config(self, cfg: AppConfig) -> None:
        s = cfg.sound
        self.sound_sw.setChecked(s.enabled)
        idx = self.sound_preset_combo.findData(s.preset_id)
        if idx >= 0:
            self.sound_preset_combo.setCurrentIndex(idx)
        self.sound_builtin_chk.setChecked(s.use_builtin)
        self.sound_rejected_chk.setChecked(s.play_distinct_rejected)
        self.sound_path_edit.setText(s.custom_path)
        self.sound_vol_slider.setValue(s.volume)
        self.sound_repeat_spin.setValue(s.repeat_count)

        io = cfg.image_overlay
        self.img_sw.setChecked(io.enabled)
        self.img_path_edit.setText(io.image_path)
        self._update_img_thumb()
        idx = self.img_mode_combo.findData(io.display_mode)
        if idx >= 0:
            self.img_mode_combo.setCurrentIndex(idx)
        self.img_auto_close_spin.setValue(io.auto_close_sec)
        if io.monitor_index < self.img_monitor_combo.count():
            self.img_monitor_combo.setCurrentIndex(io.monitor_index)

        mq = cfg.marquee
        self.mq_sw.setChecked(mq.enabled)
        self.mq_text_edit.setText(mq.text_template)
        idx = self.mq_pos_combo.findData(mq.position)
        if idx >= 0:
            self.mq_pos_combo.setCurrentIndex(idx)
        idx = self.mq_fps_combo.findData(mq.fps_mode)
        if idx >= 0:
            self.mq_fps_combo.setCurrentIndex(idx)
        self.mq_font_spin.setValue(mq.font_size)
        self.mq_color_edit.setText(mq.text_color)
        self.mq_speed_spin.setValue(mq.speed_px_per_sec)
        self.mq_repeat_spin.setValue(mq.repeat_count)
        if mq.monitor_index < self.mq_monitor_combo.count():
            self.mq_monitor_combo.setCurrentIndex(mq.monitor_index)

        wh = cfg.webhook
        self.wh_sw.setChecked(wh.enabled)
        idx = self.wh_provider_combo.findData(wh.provider)
        if idx >= 0:
            self.wh_provider_combo.setCurrentIndex(idx)
        self.wh_url_edit.setText(wh.url)
        self.wh_secret_edit.setText(wh.secret)
        self.wh_title_edit.setText(wh.custom_title)

        self.tray_sw.setChecked(cfg.tray.enabled)
        self.flash_sw.setChecked(cfg.tray.flash_main_window)
        self.hud_sw.setChecked(cfg.hud.enabled)
        self.hud_crops_sw.setChecked(cfg.hud.show_live_crops)

    def apply_to_config(self, cfg: AppConfig) -> None:
        cfg.sound.enabled = self.sound_sw.isChecked()
        cfg.sound.preset_id = str(self.sound_preset_combo.currentData() or "celestial")
        cfg.sound.use_builtin = self.sound_builtin_chk.isChecked()
        cfg.sound.play_distinct_rejected = self.sound_rejected_chk.isChecked()
        cfg.sound.custom_path = self.sound_path_edit.text().strip()
        cfg.sound.volume = self.sound_vol_slider.value()
        cfg.sound.repeat_count = self.sound_repeat_spin.value()

        cfg.image_overlay.enabled = self.img_sw.isChecked()
        cfg.image_overlay.image_path = self.img_path_edit.text().strip()
        cfg.image_overlay.display_mode = str(self.img_mode_combo.currentData() or "contain")
        cfg.image_overlay.auto_close_sec = self.img_auto_close_spin.value()
        cfg.image_overlay.monitor_index = int(self.img_monitor_combo.currentData() or 0)

        cfg.marquee.enabled = self.mq_sw.isChecked()
        cfg.marquee.text_template = self.mq_text_edit.text().strip()
        cfg.marquee.position = str(self.mq_pos_combo.currentData() or "top")
        cfg.marquee.fps_mode = str(self.mq_fps_combo.currentData() or "native")
        cfg.marquee.font_size = self.mq_font_spin.value()
        cfg.marquee.text_color = self.mq_color_edit.text().strip() or "#C8FF6B"
        cfg.marquee.speed_px_per_sec = self.mq_speed_spin.value()
        cfg.marquee.repeat_count = self.mq_repeat_spin.value()
        cfg.marquee.monitor_index = int(self.mq_monitor_combo.currentData() or 0)

        cfg.webhook.enabled = self.wh_sw.isChecked()
        cfg.webhook.provider = str(self.wh_provider_combo.currentData() or "feishu")
        cfg.webhook.url = self.wh_url_edit.text().strip()
        cfg.webhook.secret = self.wh_secret_edit.text().strip()
        cfg.webhook.custom_title = self.wh_title_edit.text().strip() or "千星奇域审核提示"

        cfg.tray.enabled = self.tray_sw.isChecked()
        cfg.tray.flash_main_window = self.flash_sw.isChecked()
        cfg.hud.enabled = self.hud_sw.isChecked()
        cfg.hud.show_live_crops = self.hud_crops_sw.isChecked()
