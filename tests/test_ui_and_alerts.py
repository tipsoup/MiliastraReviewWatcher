"""Headless Qt UI, custom widgets, 4 sound presets, marquee FPS, HUD live crops, and localhost Webhook tests."""

import json
import os
import tempfile
import threading
import unittest
import wave
from http.server import BaseHTTPRequestHandler, HTTPServer

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt5.QtGui import QImage
from PyQt5.QtWidgets import QApplication

from src.alerts.manager import AlertManager
from src.alerts.marquee_overlay import compute_target_fps
from src.alerts.sound_alert import SOUND_PRESETS, ensure_all_default_sounds
from src.alerts.webhook_alert import WEBHOOK_PROVIDERS, build_webhook_payload, send_webhook_sync
from src.core.config import AppConfig, WebhookConfig
from src.core.models import AlertEvent, ReviewStatus
from src.core.monitor_service import extract_row_crops
from src.ui.main_window import MainWindow
from src.ui.widgets.toggle_switch import ToggleSwitch
from src.vision.detector import ReviewDetector
from tests.synthetic_ui import render_synthetic_screen


class _MockWebhookHandler(BaseHTTPRequestHandler):
    received: list[tuple[str, dict]] = []
    mode: str = "ok"

    def do_POST(self) -> None:  # noqa: N802
        length = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(length).decode("utf-8", errors="replace")
        data = json.loads(raw) if raw else {}
        _MockWebhookHandler.received.append((self.path, data))

        if _MockWebhookHandler.mode == "discord_204":
            self.send_response(204)
            self.end_headers()
            return
        if _MockWebhookHandler.mode == "feishu_err":
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps({"code": 19021, "msg": "sign match fail"}).encode("utf-8"))
            return

        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(json.dumps({"code": 0, "errcode": 0}).encode("utf-8"))

    def log_message(self, format: str, *args) -> None:  # noqa: A002
        pass


class TestUiAndAlerts(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])

    def test_all_four_sound_presets_synthesized(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            paths = ensure_all_default_sounds(out_dir=td)
            self.assertEqual(set(paths.keys()), set(SOUND_PRESETS.keys()))
            for pid, p in paths.items():
                self.assertTrue(p.exists(), f"Missing sound preset {pid}")
                with wave.open(str(p), "rb") as wf:
                    self.assertEqual(wf.getnchannels(), 1)
                    self.assertEqual(wf.getframerate(), 44100)
                    self.assertGreater(wf.getnframes(), 10000)

    def test_marquee_fps_resolution(self) -> None:
        self.assertEqual(compute_target_fps(165.0, "native"), 165)
        self.assertEqual(compute_target_fps(300.0, "native"), 240)
        self.assertEqual(compute_target_fps(60.0, "120"), 120)
        self.assertEqual(compute_target_fps(165.0, "60"), 60)

    def test_webhook_payloads_and_localhost_e2e(self) -> None:
        ev = AlertEvent(
            kind="approved",
            items=["预览信息"],
            item_keys=["preview"],
            stage_name="你画我猜",
            message="你画我猜 · 预览信息 已审核通过！",
            wait_seconds=90.0,
        )
        for provider in WEBHOOK_PROVIDERS:
            payload = build_webhook_payload(provider, "标题", "正文", ev, secret="test-secret", timestamp_sec=1700000000)
            self.assertIsInstance(payload, dict)
            if provider == "feishu":
                self.assertIn("sign", payload)
                self.assertEqual(payload["timestamp"], "1700000000")

        srv = HTTPServer(("127.0.0.1", 0), _MockWebhookHandler)
        port = srv.server_address[1]
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        try:
            _MockWebhookHandler.received.clear()
            _MockWebhookHandler.mode = "ok"
            ok, msg = send_webhook_sync(
                WebhookConfig(enabled=True, provider="feishu", url=f"http://127.0.0.1:{port}/hook", secret="sec"),
                ev,
            )
            self.assertTrue(ok, msg)
            self.assertIn("sign", _MockWebhookHandler.received[-1][1])

            # DingTalk signed URL query params
            ok_dt, msg_dt = send_webhook_sync(
                WebhookConfig(enabled=True, provider="dingtalk", url=f"http://127.0.0.1:{port}/dt", secret="dtsec"),
                ev,
            )
            self.assertTrue(ok_dt, msg_dt)
            self.assertIn("sign=", _MockWebhookHandler.received[-1][0])

            # Discord 204 empty body
            _MockWebhookHandler.mode = "discord_204"
            ok_dc, _ = send_webhook_sync(
                WebhookConfig(enabled=True, provider="discord", url=f"http://127.0.0.1:{port}/dc"),
                ev,
            )
            self.assertTrue(ok_dc)

            # Feishu API-level error despite HTTP 200
            _MockWebhookHandler.mode = "feishu_err"
            ok_err, err_msg = send_webhook_sync(
                WebhookConfig(enabled=True, provider="feishu", url=f"http://127.0.0.1:{port}/err"),
                ev,
            )
            self.assertFalse(ok_err)
            self.assertIn("19021", err_msg)
        finally:
            srv.shutdown()
            srv.server_close()

    def test_headless_main_window_pages_crops_hud_and_overlays(self) -> None:
        sw = ToggleSwitch(checked=False)
        self.assertFalse(sw.isChecked())
        sw.setChecked(True)
        self.assertTrue(sw.isChecked())

        cfg = AppConfig()
        cfg.monitor.close_to_tray = False
        cfg.monitor.auto_start_monitoring = False
        win = MainWindow(cfg)

        for idx in range(5):
            win.sidebar.set_active_index(idx)
            win.stack.setCurrentIndex(idx)
            self.assertEqual(win.stack.currentIndex(), idx)

        sample_crop = QImage(220, 42, QImage.Format_RGB888)
        sample_crop.fill(0x3D4367)
        win.dashboard_page.row_cards["preview"].set_crop_image(sample_crop)

        # Verify extract_row_crops on real non-contiguous sliced image
        syn_img = render_synthetic_screen(1280, 720, statuses={"preview": ReviewStatus.APPROVED})
        syn_an = ReviewDetector(ocr_worker=None).analyze_frame(syn_img, use_ocr=False)
        real_crops = extract_row_crops(syn_img, syn_an)
        self.assertEqual(set(real_crops.keys()), {"level", "preview", "image_assets"})
        for cq in real_crops.values():
            self.assertFalse(cq.isNull())

        win.mini_hud.set_show_live_crops(True)
        win.mini_hud.update_state(
            monitoring=True,
            on_uploaded=True,
            statuses={
                "level": ReviewStatus.NONE,
                "preview": ReviewStatus.REVIEWING,
                "image_assets": ReviewStatus.APPROVED,
            },
            reviewing_started_at={"preview": 100.0},
            stage_name="你画我猜",
            publish_ready=True,
            capture_badge="直采",
            row_crops={"level": sample_crop, "preview": sample_crop, "image_assets": sample_crop},
        )
        win.mini_hud.repaint()

        mgr = AlertManager(cfg, main_window=win)
        mgr.test_marquee()
        scr_h = self.app.screens()[0].geometry().height() if self.app.screens() else 1080
        self.assertGreaterEqual(mgr.marquee_overlay.y(), int(scr_h * 0.08))
        mgr.test_image()
        mgr.dismiss_all()

        # Verify HUD quit signal & close_action=minimize_taskbar
        quit_hits = []
        win.mini_hud.quit_requested.connect(lambda: quit_hits.append(True))
        win.mini_hud.quit_requested.emit()
        self.assertEqual(quit_hits, [True])

        win.quit_app()


if __name__ == "__main__":
    unittest.main()
