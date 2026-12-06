"""Background monitoring orchestration service decoupled from UI."""

from __future__ import annotations

import threading
import time
from typing import Optional

import cv2
import numpy as np
from PyQt5.QtCore import QThread, pyqtSignal
from PyQt5.QtGui import QImage

from ..infra.logging_setup import get_logger
from ..infra.window_capture import CaptureStatus, capture_window_client, close_wgc_capture, find_genshin_windows
from ..vision.detector import ReviewDetector, render_debug_overlay
from .config import AppConfig
from .models import FrameAnalysis, SessionStats, StateMachineOutput


def rgb_to_qimage(img_rgb: np.ndarray) -> QImage:
    arr = np.ascontiguousarray(img_rgb, dtype=np.uint8)
    h, w, ch = arr.shape
    return QImage(arr.tobytes(), w, h, ch * w, QImage.Format_RGB888).copy()


def extract_row_crops(img_rgb: np.ndarray, analysis: FrameAnalysis) -> dict[str, QImage]:
    """Crop each of the 3 row regions from the captured frame as crisp QImages."""
    crops: dict[str, QImage] = {}
    h, w = img_rgb.shape[:2]
    for key, rr in analysis.rows.items():
        x0, y0, x1, y1 = rr.row_bbox
        x0 = max(0, min(w - 1, x0))
        y0 = max(0, min(h - 1, y0))
        x1 = max(x0 + 1, min(w, x1))
        y1 = max(y0 + 1, min(h, y1))
        patch = img_rgb[y0:y1, x0:x1]
        if patch.size > 0:
            crops[key] = rgb_to_qimage(patch)
    return crops


class MonitorService(QThread):
    """Polls target window read-only, runs detection + state machine, emits UI signals."""

    frame_processed = pyqtSignal(object, object, object, object, object, str)
    # (FrameAnalysis | None, StateMachineOutput | None, QImage | None, dict[str, QImage], SessionStats, status_msg)
    elevation_needed = pyqtSignal(bool)
    log_message = pyqtSignal(str, str)

    def __init__(
        self,
        config: AppConfig,
        detector: ReviewDetector,
        state_machine: ReviewStateMachine,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self._lock = threading.Lock()
        self._config = config
        self._detector = detector
        self._state_machine = state_machine
        self._target_hwnd: int = 0
        self._stop_event = threading.Event()
        self._stats = SessionStats()
        self._logger = get_logger()
        self._last_cloaked_logged = False
        self._last_capture_status: Optional[CaptureStatus] = None
        self._last_capture_msg: str = ""
        self._last_elevation_hint_logged = False

    def set_target_hwnd(self, hwnd: int) -> None:
        with self._lock:
            self._target_hwnd = int(hwnd)

    def update_config(self, config: AppConfig) -> None:
        with self._lock:
            self._config = config
            self._state_machine.update_config(config.monitor)
            if self._detector.ocr_worker is not None:
                self._detector.ocr_worker.set_preferred_language(config.monitor.game_language)

    def stop_monitoring(self) -> None:
        self._stop_event.set()

    def _emit_log(self, level: str, msg: str) -> None:
        self.log_message.emit(level, msg)
        if level == "WARNING":
            self._logger.warning(msg)
        elif level == "ERROR":
            self._logger.error(msg)
        else:
            self._logger.info(msg)

    def run(self) -> None:
        self._stop_event.clear()
        self._stats = SessionStats(started_at=time.time())
        self._emit_log("INFO", "监测服务已启动（纯只读画面监测，不执行任何键鼠操作）")

        try:
            while not self._stop_event.is_set():
                t0 = time.perf_counter()
                with self._lock:
                    cfg = self._config
                    hwnd = self._target_hwnd

                if not hwnd:
                    wins = find_genshin_windows()
                    if wins:
                        hwnd = wins[0].hwnd
                        with self._lock:
                            self._target_hwnd = hwnd
                        self._emit_log("INFO", f"已自动关联目标窗口: {wins[0].display_label()}")

                if not hwnd:
                    self.elevation_needed.emit(False)
                    self.frame_processed.emit(None, None, None, {}, self._stats, "未检测到目标窗口，等待启动…")
                else:
                    cap = capture_window_client(hwnd, mode=cfg.monitor.capture_mode)
                    self.elevation_needed.emit(bool(cap.needs_elevation))
                    if cap.needs_elevation and not self._last_elevation_hint_logged:
                        self._last_elevation_hint_logged = True
                        self._emit_log(
                            "WARNING",
                            "检测到《原神》为管理员权限，当前普通权限已回退至「屏幕捕获」（Edge 等前置窗口会遮挡画面）；"
                            "请点击顶部「以管理员权限重启」解锁 WGC 穿透直采",
                        )
                    elif not cap.needs_elevation:
                        self._last_elevation_hint_logged = False

                    if cap.status != self._last_capture_status or (
                        cap.status != CaptureStatus.OK and cap.message != self._last_capture_msg
                    ):
                        if cap.status == CaptureStatus.OK and self._last_capture_status not in (None, CaptureStatus.OK):
                            self._emit_log("INFO", f"画面捕获已恢复正常（{cap.method}）")
                        elif cap.status in (CaptureStatus.MINIMIZED, CaptureStatus.BLACK_OR_OCCLUDED):
                            self._emit_log("WARNING", cap.message)
                        self._last_capture_status = cap.status
                        self._last_capture_msg = cap.message

                    if cap.status != CaptureStatus.OK or cap.image_rgb is None:
                        if cap.status == CaptureStatus.NOT_FOUND:
                            with self._lock:
                                self._target_hwnd = 0
                        self.frame_processed.emit(None, None, None, {}, self._stats, cap.message)
                    else:
                        if cap.is_cloaked and not self._last_cloaked_logged:
                            self._last_cloaked_logged = True
                            self._emit_log(
                                "INFO",
                                "已建立跨虚拟桌面直采链路：目标窗口位于其他虚拟桌面，当前桌面可正常操作且不影响监测",
                            )
                        elif not cap.is_cloaked:
                            self._last_cloaked_logged = False

                        if self._detector.ocr_worker is not None:
                            self._detector.ocr_worker.set_preferred_language(cfg.monitor.game_language)

                        analysis: FrameAnalysis = self._detector.analyze_frame(
                            cap.image_rgb,
                            use_ocr=cfg.monitor.use_ocr,
                            ocr_heartbeat_ticks=cfg.monitor.ocr_heartbeat_ticks,
                            calibration=cfg.roi,
                            game_language=cfg.monitor.game_language,
                        )
                        with self._lock:
                            sm_out: StateMachineOutput = self._state_machine.process(analysis)

                        # Force fresh OCR of stage name right before alerting/recording
                        if sm_out.events and cfg.monitor.use_ocr:
                            fresh_stage = self._detector.refresh_stage_name(cap.image_rgb, calibration=cfg.roi)
                            if fresh_stage:
                                analysis.stage_name = fresh_stage
                                for ev in sm_out.events:
                                    if ev.stage_name != fresh_stage:
                                        old_s = ev.stage_name or "当前奇域"
                                        ev.stage_name = fresh_stage
                                        ev.message = ev.message.replace(old_s, fresh_stage, 1) if old_s in ev.message else f"{fresh_stage} · {'、'.join(ev.items)}"
                                for rec in sm_out.history_records:
                                    if rec.stage_name != fresh_stage:
                                        old_s = rec.stage_name or "当前奇域"
                                        rec.stage_name = fresh_stage
                                        rec.message = rec.message.replace(old_s, fresh_stage, 1) if old_s in rec.message else f"{fresh_stage} · {'、'.join(rec.items)}"

                        self._stats.frames_captured += 1
                        if analysis.ocr_used:
                            self._stats.ocr_calls += 1
                        self._stats.alerts_fired += len(sm_out.events)
                        self._stats.last_latency_ms = (time.perf_counter() - t0) * 1000.0

                        row_crops = extract_row_crops(cap.image_rgb, analysis)

                        qimg: Optional[QImage] = None
                        if cfg.monitor.show_preview_thumbnail:
                            vis = render_debug_overlay(cap.image_rgb, analysis, calibration=cfg.roi)
                            h, w = vis.shape[:2]
                            if w > 560:
                                scale = 560.0 / w
                                vis = cv2.resize(
                                    vis,
                                    (560, max(1, int(round(h * scale)))),
                                    interpolation=cv2.INTER_AREA,
                                )
                            qimg = rgb_to_qimage(vis)

                        occ_tag = " · 有前置窗口遮挡" if (cap.is_occluded and cap.method == "屏幕捕获") else ""
                        if analysis.is_uploaded_page:
                            msg = f"已上传页签监测中 · {cap.method}{occ_tag} · {self._stats.last_latency_ms:.0f}ms"
                        else:
                            msg = f"{analysis.notes} · {cap.method}"
                        self.frame_processed.emit(analysis, sm_out, qimg, row_crops, self._stats, msg)

                self._stop_event.wait(max(1.0, float(cfg.monitor.poll_interval_sec)))
        finally:
            close_wgc_capture()
            self._emit_log("INFO", "监测服务已停止")
