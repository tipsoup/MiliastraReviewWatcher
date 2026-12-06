"""Main frameless Fluent/QQNT-grade application window."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Callable, Optional

import cv2
from PyQt5.QtCore import Qt, QTimer
from PyQt5.QtGui import QImage, QKeySequence
from PyQt5.QtWidgets import (
    QApplication,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QMainWindow,
    QMenu,
    QShortcut,
    QSizeGrip,
    QStackedWidget,
    QSystemTrayIcon,
    QVBoxLayout,
    QWidget,
)

from .. import APP_NAME
from ..alerts.manager import AlertManager
from ..alerts.mini_hud import MiniStatusHud
from ..core.config import AppConfig, load_config, save_config
from ..core.history import HistoryStore
from ..core.models import FrameAnalysis, ReviewStatus, SessionStats, StateMachineOutput
from ..core.monitor_service import MonitorService, extract_row_crops, rgb_to_qimage
from ..core.state_machine import ReviewStateMachine
from ..infra.logging_setup import get_logger
from ..infra.window_capture import (
    CaptureStatus,
    WindowInfo,
    capture_from_file,
    close_wgc_capture,
    find_genshin_windows,
    is_current_process_admin,
    is_window_process_elevated,
    relaunch_self_as_admin,
    set_window_exclude_from_capture,
)
from ..vision.detector import ReviewDetector, render_debug_overlay
from ..vision.ocr_worker import WinRTOcrWorker
from .pages.alerts_page import AlertsPage
from .pages.dashboard_page import DashboardPage
from .pages.history_page import HistoryPage
from .pages.log_page import LogPage
from .pages.settings_page import SettingsPage
from .theme import THEME_QSS, build_app_icon
from .widgets.onboarding_overlay import OnboardingOverlay, OnboardingStep
from .widgets.sidebar import Sidebar
from .widgets.titlebar import CustomTitleBar


class MainWindow(QMainWindow):
    """Primary desktop shell for 千星奇域审核提示器."""

    def __init__(self, config: Optional[AppConfig] = None) -> None:
        super().__init__()
        self.config = config if config is not None else load_config()
        self._logger = get_logger()

        self.setWindowFlags(
            Qt.Window | Qt.FramelessWindowHint | Qt.WindowMinMaxButtonsHint | Qt.WindowSystemMenuHint
        )
        self.setWindowTitle(f"{APP_NAME}（只读监测版）")
        self.setWindowIcon(build_app_icon())
        self.resize(1180, 780)
        self.setMinimumSize(960, 640)
        self.setStyleSheet(THEME_QSS)

        self.ocr_worker = WinRTOcrWorker(preferred_language=self.config.monitor.game_language)
        self.detector = ReviewDetector(self.ocr_worker)
        self.state_machine = ReviewStateMachine(self.config.monitor)
        self.history_store = HistoryStore()

        self._windows: list[WindowInfo] = []
        self._service: Optional[MonitorService] = None
        self._tray: Optional[QSystemTrayIcon] = None
        self._onboarding: Optional[OnboardingOverlay] = None
        self._force_quit = False
        self._screen_capture_fallback_active = False
        self._release_guard_cb: Optional[Callable[[], None]] = None

        self.alert_manager = AlertManager(self.config, main_window=self)
        self.mini_hud = MiniStatusHud()

        self._build_ui()
        self._connect_signals()
        self._setup_tray()
        self._setup_shortcuts()

        self._sync_config_to_all_pages()
        self.refresh_windows()
        self._sync_hud_visibility()

        self._append_log("INFO", "程序就绪。绝不对目标游戏窗口执行任何点击、按键或切窗操作。")
        if self.config.monitor.auto_start_monitoring:
            self.toggle_monitoring()
        if (
            not self.config.monitor.onboarding_completed
            and os.environ.get("QT_QPA_PLATFORM", "").lower() != "offscreen"
        ):
            QTimer.singleShot(350, self.start_onboarding)

    def set_release_guard_callback(self, cb: Optional[Callable[[], None]]) -> None:
        self._release_guard_cb = cb

    def _sync_capture_exclusion(self) -> None:
        should_exclude = bool(self.config.monitor.exclude_self_from_capture) and self._screen_capture_fallback_active
        set_window_exclude_from_capture(int(self.winId()), should_exclude)
        self.mini_hud.set_exclude_from_capture(should_exclude)
        self.alert_manager.set_exclude_from_capture(should_exclude)

    def showEvent(self, event) -> None:  # type: ignore[override]
        super().showEvent(event)
        self._sync_capture_exclusion()

    def _build_ui(self) -> None:
        shell = QFrame()
        shell.setObjectName("AppShell")
        self.setCentralWidget(shell)
        shell_v = QVBoxLayout(shell)
        shell_v.setContentsMargins(1, 1, 1, 1)
        shell_v.setSpacing(0)

        self.titlebar = CustomTitleBar()
        shell_v.addWidget(self.titlebar)

        body = QWidget()
        root = QHBoxLayout(body)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        self.sidebar = Sidebar()
        root.addWidget(self.sidebar)

        self.stack = QStackedWidget()
        self.dashboard_page = DashboardPage()
        self.alerts_page = AlertsPage()
        self.settings_page = SettingsPage()
        self.history_page = HistoryPage(self.history_store)
        self.log_page = LogPage()

        self.stack.addWidget(self.dashboard_page)
        self.stack.addWidget(self.alerts_page)
        self.stack.addWidget(self.settings_page)
        self.stack.addWidget(self.history_page)
        self.stack.addWidget(self.log_page)
        root.addWidget(self.stack, 1)
        shell_v.addWidget(body, 1)

        # Bottom-right resize grip for frameless window
        grip_row = QHBoxLayout()
        grip_row.setContentsMargins(0, 0, 4, 2)
        grip_row.addStretch(1)
        grip = QSizeGrip(shell)
        grip.setFixedSize(14, 14)
        grip_row.addWidget(grip)
        shell_v.addLayout(grip_row)

    def _connect_signals(self) -> None:
        self.titlebar.minimize_clicked.connect(self.showMinimized)
        self.titlebar.maximize_clicked.connect(self._toggle_maximize)
        self.titlebar.close_clicked.connect(self.close)

        self.sidebar.page_selected.connect(self.stack.setCurrentIndex)
        self.sidebar.onboarding_clicked.connect(self.start_onboarding)
        self.sidebar.quit_clicked.connect(self.quit_app)

        self.dashboard_page.toggle_monitoring_clicked.connect(self.toggle_monitoring)
        self.dashboard_page.reset_baseline_clicked.connect(self._on_reset_baseline)
        self.dashboard_page.dismiss_alerts_clicked.connect(self.alert_manager.dismiss_all)
        self.dashboard_page.test_screenshot_clicked.connect(self._on_test_screenshot_file)
        self.dashboard_page.screenshot_dropped.connect(self._run_offline_file)
        self.dashboard_page.refresh_windows_clicked.connect(self.refresh_windows)
        self.dashboard_page.window_selected.connect(self._on_window_selected)
        self.dashboard_page.quick_toggle_changed.connect(self._on_quick_toggles_changed)
        self.dashboard_page.elevate_requested.connect(self._on_relaunch_as_admin)

        self.alerts_page.save_requested.connect(self._save_all_pages_to_config)
        self.alerts_page.test_sound_requested.connect(self._on_test_sound)
        self.alerts_page.test_image_requested.connect(self._on_test_image)
        self.alerts_page.test_marquee_requested.connect(self._on_test_marquee)
        self.alerts_page.test_webhook_requested.connect(self._on_test_webhook)
        self.alerts_page.test_all_requested.connect(self._on_test_all)

        self.settings_page.save_requested.connect(self._save_all_pages_to_config)
        self.settings_page.replay_onboarding_requested.connect(self.start_onboarding)
        self.history_page.clear_requested.connect(self._on_clear_history)

        self.alert_manager.webhook_finished.connect(self._on_webhook_finished)
        self.mini_hud.position_changed.connect(self._on_hud_moved)
        self.mini_hud.live_crops_toggled.connect(self._on_hud_live_crops_toggled)
        self.mini_hud.toggle_monitoring_requested.connect(self.toggle_monitoring)
        self.mini_hud.dismiss_alerts_requested.connect(self.alert_manager.dismiss_all)
        self.mini_hud.restore_requested.connect(self.restore_from_tray)
        self.mini_hud.hide_requested.connect(self._on_hud_hidden_by_user)
        self.mini_hud.quit_requested.connect(self.quit_app)

    def _toggle_maximize(self) -> None:
        if self.isMaximized():
            self.showNormal()
        else:
            self.showMaximized()

    def _setup_tray(self) -> None:
        if not QSystemTrayIcon.isSystemTrayAvailable():
            return
        tray = QSystemTrayIcon(build_app_icon(), self)
        menu = QMenu()
        a_show = menu.addAction("显示主界面")
        a_show.triggered.connect(self.restore_from_tray)
        a_toggle = menu.addAction("开始 / 暂停监测")
        a_toggle.triggered.connect(self.toggle_monitoring)
        a_dismiss = menu.addAction("关闭当前提醒")
        a_dismiss.triggered.connect(self.alert_manager.dismiss_all)
        menu.addSeparator()
        a_quit = menu.addAction("退出程序")
        a_quit.triggered.connect(self.quit_app)

        tray.setContextMenu(menu)
        tray.activated.connect(self._on_tray_activated)
        tray.show()
        self._tray = tray
        self.alert_manager.set_tray_icon(tray)

    def _setup_shortcuts(self) -> None:
        sc_toggle = QShortcut(QKeySequence("Ctrl+M"), self)
        sc_toggle.activated.connect(self.toggle_monitoring)
        sc_esc = QShortcut(QKeySequence("Escape"), self)
        sc_esc.activated.connect(self.alert_manager.dismiss_all)

    def restore_from_tray(self) -> None:
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def _on_tray_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason in (QSystemTrayIcon.Trigger, QSystemTrayIcon.DoubleClick):
            self.restore_from_tray()

    def quit_app(self) -> None:
        self._force_quit = True
        self.close()

    def _sync_config_to_all_pages(self) -> None:
        self.dashboard_page.load_quick_toggles(self.config)
        self.alerts_page.load_config(self.config)
        self.settings_page.load_config(self.config)

    def _collect_all_pages_to_config(self) -> AppConfig:
        self.alerts_page.apply_to_config(self.config)
        self.settings_page.apply_to_config(self.config)
        self.config.clamp()

        self.dashboard_page.load_quick_toggles(self.config)
        self.alert_manager.update_config(self.config)
        self.state_machine.update_config(self.config.monitor)
        self.ocr_worker.set_preferred_language(self.config.monitor.game_language)
        if self.ocr_worker.available_languages:
            self.settings_page.set_detected_ocr_languages(self.ocr_worker.available_languages)
        self._sync_capture_exclusion()
        if self._service is not None:
            self._service.update_config(self.config)
        self._sync_hud_visibility()
        return self.config

    def _on_quick_toggles_changed(self) -> None:
        self.config.sound.enabled = self.dashboard_page.qt_sound.isChecked()
        self.config.marquee.enabled = self.dashboard_page.qt_marquee.isChecked()
        self.config.image_overlay.enabled = self.dashboard_page.qt_image.isChecked()
        self.config.webhook.enabled = self.dashboard_page.qt_webhook.isChecked()
        self.config.hud.enabled = self.dashboard_page.hud_btn.isChecked()

        self.alerts_page.load_config(self.config)
        self.alert_manager.update_config(self.config)
        self._sync_hud_visibility()
        try:
            save_config(self.config)
        except Exception:
            pass

    def _save_all_pages_to_config(self) -> None:
        cfg = self._collect_all_pages_to_config()
        try:
            save_config(cfg)
            self._append_log("INFO", "所有配置已保存到 config.json")
        except Exception as exc:
            self._append_log("ERROR", f"保存配置失败: {exc}")

    def _sync_hud_visibility(self) -> None:
        self.mini_hud.set_show_live_crops(self.config.hud.show_live_crops)
        if self.config.hud.enabled:
            self.mini_hud.apply_position(
                self.config.hud.pos_x,
                self.config.hud.pos_y,
                self.config.hud.opacity,
            )
            self.mini_hud.show()
        else:
            self.mini_hud.hide()

    def _on_hud_moved(self, x: int, y: int) -> None:
        self.config.hud.pos_x = x
        self.config.hud.pos_y = y

    def _on_hud_live_crops_toggled(self, enabled: bool) -> None:
        self.config.hud.show_live_crops = enabled
        self.alerts_page.load_config(self.config)

    def _on_hud_hidden_by_user(self) -> None:
        self.config.hud.enabled = False
        self.dashboard_page.load_quick_toggles(self.config)
        self.alerts_page.load_config(self.config)
        self.mini_hud.hide()

    def refresh_windows(self) -> None:
        self._windows = find_genshin_windows()
        self.dashboard_page.set_windows(self._windows)

    def _on_relaunch_as_admin(self) -> None:
        try:
            save_config(self._collect_all_pages_to_config())
        except Exception:
            pass
        if self._release_guard_cb is not None:
            try:
                self._release_guard_cb()
            except Exception:
                pass
        if relaunch_self_as_admin():
            self.quit_app()
        else:
            self._append_log("WARNING", "用户取消了管理员权限重启（无法使用 WGC 穿透 Edge 等上层窗口）")

    def _on_window_selected(self, hwnd: int) -> None:
        if self._service is not None:
            self._service.set_target_hwnd(hwnd)

    def toggle_monitoring(self) -> None:
        if self._service is not None and self._service.isRunning():
            self._service.stop_monitoring()
            self._service.wait(3000)
            self._service = None
            self._screen_capture_fallback_active = False
            self._sync_capture_exclusion()
            self.dashboard_page.set_elevation_banner_visible(False)
            self.dashboard_page.set_monitoring_active(False)
            self.sidebar.set_monitoring_active(False)
            self.mini_hud.update_state(
                monitoring=False,
                on_uploaded=False,
                statuses={k: ReviewStatus.NONE for k in ("level", "preview", "image_assets")},
                reviewing_started_at={},
                status_reason="监测已暂停",
            )
            return

        self._collect_all_pages_to_config()
        try:
            save_config(self.config)
        except Exception:
            pass
        self.detector.reset_cache()
        self.state_machine.update_config(self.config.monitor)

        svc = MonitorService(self.config, self.detector, self.state_machine, self)
        svc.set_target_hwnd(int(self.dashboard_page.win_combo.currentData() or 0))
        svc.frame_processed.connect(self._on_frame_processed)
        svc.elevation_needed.connect(self.dashboard_page.set_elevation_banner_visible)
        svc.log_message.connect(self._append_log)
        self._service = svc
        svc.start()

        self.dashboard_page.set_monitoring_active(True)
        self.sidebar.set_monitoring_active(True)

    def _on_reset_baseline(self) -> None:
        self.state_machine.reset_baseline()
        self.detector.reset_cache()
        self._append_log("INFO", "已手动重置审核状态基线")

    def _on_test_screenshot_file(self) -> None:
        fp, _ = QFileDialog.getOpenFileName(
            self, "选择截图进行离线识别测试", "", "Images (*.png *.jpg *.jpeg *.bmp)"
        )
        if fp:
            self._run_offline_file(fp)

    def _run_offline_file(self, fp: str) -> None:
        cap = capture_from_file(fp)
        if cap.status != CaptureStatus.OK or cap.image_rgb is None:
            self._append_log("WARNING", cap.message)
            return

        self._collect_all_pages_to_config()
        analysis = self.detector.analyze_frame(
            cap.image_rgb,
            use_ocr=self.config.monitor.use_ocr,
            ocr_heartbeat_ticks=1,
            calibration=self.config.roi,
            game_language=self.config.monitor.game_language,
        )
        if self.ocr_worker.available_languages:
            self.settings_page.set_detected_ocr_languages(self.ocr_worker.available_languages)
        sm_out = self.state_machine.process(analysis)
        if sm_out.events and self.config.monitor.use_ocr:
            fresh_stage = self.detector.refresh_stage_name(cap.image_rgb, calibration=self.config.roi)
            if fresh_stage:
                analysis.stage_name = fresh_stage
                for ev in sm_out.events:
                    old_s = ev.stage_name or "当前奇域"
                    ev.stage_name = fresh_stage
                    ev.message = ev.message.replace(old_s, fresh_stage, 1) if old_s in ev.message else f"{fresh_stage} · {'、'.join(ev.items)}"
                for rec in sm_out.history_records:
                    old_s = rec.stage_name or "当前奇域"
                    rec.stage_name = fresh_stage
                    rec.message = rec.message.replace(old_s, fresh_stage, 1) if old_s in rec.message else f"{fresh_stage} · {'、'.join(rec.items)}"
        row_crops = extract_row_crops(cap.image_rgb, analysis)
        vis = render_debug_overlay(cap.image_rgb, analysis, calibration=self.config.roi)
        h, w = vis.shape[:2]
        if w > 560:
            vis = cv2.resize(vis, (560, max(1, int(round(h * 560.0 / w)))), interpolation=cv2.INTER_AREA)
        qimg = rgb_to_qimage(vis)
        self._on_frame_processed(analysis, sm_out, qimg, row_crops, None, f"离线截图测试: {Path(fp).name}")

    def _on_frame_processed(
        self,
        analysis: Optional[FrameAnalysis],
        sm_out: Optional[StateMachineOutput],
        qimg: Optional[object],
        row_crops: Optional[object],
        stats: Optional[SessionStats],
        msg: str,
    ) -> None:
        crops_dict: dict[str, QImage] = row_crops if isinstance(row_crops, dict) else {}
        self.dashboard_page.update_frame(analysis, sm_out, qimg, crops_dict, stats, msg)  # type: ignore[arg-type]

        is_running = self._service is not None and self._service.isRunning()
        cap_badge = ""
        if "WGC 穿透直采" in msg:
            cap_badge = "WGC"
        elif "虚拟桌面直采" in msg:
            cap_badge = "虚桌"
        elif "窗口直采" in msg:
            cap_badge = "直采"
        elif "屏幕捕获" in msg:
            cap_badge = "屏捕"
        elif "离线" in msg:
            cap_badge = "离线"
        fallback_active = "屏幕捕获" in msg
        if fallback_active != self._screen_capture_fallback_active:
            self._screen_capture_fallback_active = fallback_active
            self._sync_capture_exclusion()
        if self.ocr_worker.available_languages:
            self.settings_page.set_detected_ocr_languages(self.ocr_worker.available_languages)

        if analysis is None:
            self.mini_hud.update_state(
                monitoring=is_running,
                on_uploaded=False,
                statuses={k: ReviewStatus.NONE for k in ("level", "preview", "image_assets")},
                reviewing_started_at={},
                capture_badge=cap_badge,
                status_reason=msg[:24] if msg else "等待目标窗口",
            )
            return

        if sm_out is not None:
            hud_statuses = {
                k: (
                    sm_out.confirmed_statuses[k]
                    if sm_out.confirmed_statuses.get(k, ReviewStatus.UNKNOWN) != ReviewStatus.UNKNOWN
                    else (analysis.rows[k].status if k in analysis.rows else ReviewStatus.UNKNOWN)
                )
                for k in ("level", "preview", "image_assets")
            }
            self.mini_hud.update_state(
                monitoring=is_running or bool(crops_dict),
                on_uploaded=sm_out.is_on_uploaded_page,
                statuses=hud_statuses,
                reviewing_started_at=sm_out.reviewing_started_at,
                stage_name=analysis.stage_name,
                tab_detected=analysis.tab_detected,
                publish_ready=analysis.publish_button_visible,
                capture_badge=cap_badge,
                status_reason=analysis.notes,
                row_crops=crops_dict,
            )

            if sm_out.stage_switched:
                self._append_log("INFO", "检测到切换了选中的奇域关卡，已自动重置监测基线")
            for rec in sm_out.history_records:
                self.history_store.append(rec)
            if sm_out.history_records:
                self.history_page.refresh()

            for ev in sm_out.events:
                self._append_log("ALERT", f"[触发提醒:{ev.kind}] {ev.message}")
                self.alert_manager.trigger(ev)

    def _on_clear_history(self) -> None:
        self.history_store.clear()
        self.history_page.refresh()
        self._append_log("INFO", "已清空审核历史记录")

    def _on_test_sound(self) -> None:
        self._collect_all_pages_to_config()
        self.alert_manager.test_sound()

    def _on_test_image(self) -> None:
        self._collect_all_pages_to_config()
        self.alert_manager.test_image()

    def _on_test_marquee(self) -> None:
        self._collect_all_pages_to_config()
        self.alert_manager.test_marquee()

    def _on_test_webhook(self) -> None:
        self._collect_all_pages_to_config()
        self.alerts_page.set_webhook_feedback(True, "正在发送测试推送…")
        self.alert_manager.test_webhook()

    def _on_test_all(self) -> None:
        self._collect_all_pages_to_config()
        self.alert_manager.test_all()

    def _on_webhook_finished(self, ok: bool, msg: str) -> None:
        self.alerts_page.set_webhook_feedback(ok, msg)
        self._append_log("INFO" if ok else "WARNING", f"Webhook 推送结果: {msg}")

    def _switch_nav_page(self, index: int) -> None:
        self.sidebar.set_active_index(index)
        self.stack.setCurrentIndex(index)

    def start_onboarding(self) -> Optional[OnboardingOverlay]:
        if self._onboarding is not None:
            return self._onboarding
        self._switch_nav_page(0)
        steps = [
            OnboardingStep(
                title="欢迎使用 · 100% 只读安全监测",
                body_html=(
                    "本程序<b>绝不向《原神》发送任何点击、按键或切窗指令</b>。<br><br>"
                    "启动《原神》并停留在千星奇域<b>「已上传」</b>页签后，点击此处<b>刷新窗口</b>即可锁定目标；"
                    "目前已支持<b>简体/繁體/英/日/韩及全语种客户端</b>自动识别。"
                ),
                target_getter=lambda: self.dashboard_page.top_card,
                page_index=0,
            ),
            OnboardingStep(
                title="后台挂机与穿透遮挡",
                body_html=(
                    "<b>想一边刷 Edge 网页/看剧、一边让《原神》在后台挂机监测？</b><br>"
                    "1. 将《原神》设为<b>无边框窗口</b>或<b>窗口模式</b>（<i>勿用独占全屏，切勿最小化</i>）；<br>"
                    "2. 因《原神》默认以管理员权限运行，若提示权限隔离，点击顶部<b>「以管理员权限重启」</b>即可启用 <b>WGC 穿透直采</b>，无视 Edge 等任何窗口遮挡；<br>"
                    "3. <b>双屏玩家</b>直接将《原神》拖到副屏展开即可。"
                ),
                target_getter=lambda: self.dashboard_page.preview_canvas,
                page_index=0,
            ),
            OnboardingStep(
                title="三栏实景切片 & 防误报保护",
                body_html=(
                    "此处同步展示<b>关卡 / 预览信息 / 图片资产</b>的实时原图切片与等待耗时。<br><br>"
                    "切换到其他奇域时会自动重置基线，并在触发提醒前强制复核奇域名称，防止播报错误。"
                ),
                target_getter=lambda: self.dashboard_page.cards_container,
                page_index=0,
            ),
            OnboardingStep(
                title="过审自动提醒 & 悬浮状态窗",
                body_html=(
                    "可自由勾选<b>播放音效 / 滚动字幕 / 全屏图片 / 远程推送</b>，也可开启右上角 <b>1:1 悬浮状态窗</b>。<br>"
                    "悬浮窗右键菜单支持随时恢复主界面或退出程序。"
                ),
                target_getter=lambda: self.dashboard_page.alert_strip,
                page_index=0,
            ),
            OnboardingStep(
                title="一键开始挂机 · 随时离线试跑",
                body_html=(
                    "点击<b>「开始挂机监测 (Ctrl+M)」</b>即可开始挂机；也可点右侧<b>「导入截图测试」</b>离线验证。<br><br>"
                    "如需切换游戏语言或重温本教程，可随时前往左侧<b>「监测与校准」</b>或点击侧边栏<b>「新手引导」</b>。"
                ),
                target_getter=lambda: self.dashboard_page.start_btn,
                page_index=0,
            ),
        ]
        overlay = OnboardingOverlay(self, steps, on_switch_page=self._switch_nav_page)
        overlay.finished.connect(self._on_onboarding_finished)
        overlay.show()
        overlay.raise_()
        self._onboarding = overlay
        return overlay

    def _on_onboarding_finished(self, completed: bool) -> None:
        self._onboarding = None
        self.config.monitor.onboarding_completed = True
        try:
            save_config(self.config)
        except Exception:
            pass
        self._append_log("INFO", "已完成首次使用引导教程" if completed else "已跳过引导教程（可在侧边栏随时重新打开）")

    def _append_log(self, level: str, message: str) -> None:
        self.log_page.append_log(level, message)

    def closeEvent(self, event) -> None:  # type: ignore[override]
        if not self._force_quit:
            action = self.config.monitor.close_action
            if action == "minimize_taskbar":
                event.ignore()
                self.showMinimized()
                return
            if action == "hide_tray" and self._tray is not None and self._tray.isVisible():
                event.ignore()
                self.hide()
                self._tray.showMessage(
                    APP_NAME,
                    "程序已隐藏到系统托盘，继续在后台静默监测。",
                    QSystemTrayIcon.Information,
                    3000,
                )
                return

        if self._service is not None and self._service.isRunning():
            self._service.stop_monitoring()
            self._service.wait(3000)
        self.alert_manager.dismiss_all()
        self.mini_hud.hide()
        close_wgc_capture()
        self.ocr_worker.close()
        if self._tray is not None:
            self._tray.hide()
        try:
            save_config(self._collect_all_pages_to_config())
        except Exception:
            pass
        event.accept()
        if self._force_quit or self.config.monitor.close_action == "exit":
            app = QApplication.instance()
            if app is not None:
                app.quit()
