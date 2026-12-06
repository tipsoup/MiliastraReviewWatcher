"""Tests for zero-sample multi-language detection, virtual desktop cloaking, config v4, and onboarding."""

from __future__ import annotations

import os
import struct
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
from PIL import Image
from PyQt5.QtWidgets import QApplication, QPushButton, QVBoxLayout, QWidget

import build_exe

from src.core.config import AppConfig, CURRENT_SCHEMA_VERSION, load_config, save_config
from src.core.models import ReviewStatus
from src.infra import wgc_capture, window_capture
from src.infra.single_instance import SingleInstanceGuard
from src.ui.main_window import MainWindow
from src.ui.pages.dashboard_page import DashboardPage
from src.ui.widgets.onboarding_overlay import OnboardingOverlay, OnboardingStep
from src.vision.detector import ReviewDetector
from src.vision.multilang import (
    is_stage_metadata_line,
    matches_uploaded_top_bar,
    parse_multilang_status,
    select_ocr_language_tag,
)
from tests.synthetic_ui import render_synthetic_screen


_QT_APP: QApplication | None = None


def _ensure_qt() -> QApplication:
    global _QT_APP
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    _QT_APP = app  # keep alive for process lifetime
    return app  # type: ignore[return-value]


class TestMultilangParsing(unittest.TestCase):
    def test_status_parsing_all_languages_and_negation_precedence(self) -> None:
        cases = [
            # Rejected must take precedence over Approved substrings
            ("未通过", ReviewStatus.REJECTED),
            ("审核未通过", ReviewStatus.REJECTED),
            ("審核未通過", ReviewStatus.REJECTED),
            ("Not Approved", ReviewStatus.REJECTED),
            ("Preview Info / Not Approved", ReviewStatus.REJECTED),
            ("Review Failed", ReviewStatus.REJECTED),
            ("審査未通過", ReviewStatus.REJECTED),
            ("不通過", ReviewStatus.REJECTED),
            ("미통과", ReviewStatus.REJECTED),
            ("반려", ReviewStatus.REJECTED),
            ("nicht genehmigt", ReviewStatus.REJECTED),
            ("Refusé", ReviewStatus.REJECTED),
            ("Не одобрено", ReviewStatus.REJECTED),
            # Reviewing
            ("审核中", ReviewStatus.REVIEWING),
            ("審核中", ReviewStatus.REVIEWING),
            ("Under Review", ReviewStatus.REVIEWING),
            ("In Review", ReviewStatus.REVIEWING),
            ("審査中", ReviewStatus.REVIEWING),
            ("심사 중", ReviewStatus.REVIEWING),
            ("검토 중", ReviewStatus.REVIEWING),
            ("In Prüfung", ReviewStatus.REVIEWING),
            ("En cours d'examen", ReviewStatus.REVIEWING),
            ("На проверке", ReviewStatus.REVIEWING),
            # Approved
            ("审核通过", ReviewStatus.APPROVED),
            ("審核通過", ReviewStatus.APPROVED),
            ("Approved", ReviewStatus.APPROVED),
            ("Review Passed", ReviewStatus.APPROVED),
            ("審査通過", ReviewStatus.APPROVED),
            ("심사 통과", ReviewStatus.APPROVED),
            ("승인됨", ReviewStatus.APPROVED),
            ("Genehmigt", ReviewStatus.APPROVED),
            ("Approuvé", ReviewStatus.APPROVED),
            ("Одобрено", ReviewStatus.APPROVED),
        ]
        for text, expected in cases:
            self.assertEqual(parse_multilang_status(text), expected, f"Failed for {text!r}")
        self.assertIsNone(parse_multilang_status("Preview Information"))
        self.assertIsNone(parse_multilang_status(""))

    def test_top_bar_and_metadata_filters(self) -> None:
        self.assertTrue(matches_uploaded_top_bar("本地存档 已上传"))
        self.assertTrue(matches_uploaded_top_bar("Local   Uploaded"))
        self.assertTrue(matches_uploaded_top_bar("ローカル アップロード"))
        self.assertTrue(matches_uploaded_top_bar("로컬 업로드"))
        self.assertFalse(matches_uploaded_top_bar("Settings Graphics Audio"))

        self.assertTrue(is_stage_metadata_line("关卡GUID 10000000001"))
        self.assertTrue(is_stage_metadata_line("Version 3.03 2026-12-06"))
        self.assertTrue(is_stage_metadata_line("バージョン 3.03"))
        self.assertTrue(is_stage_metadata_line("버전 3.03"))
        self.assertTrue(is_stage_metadata_line("v3.03"))
        self.assertFalse(is_stage_metadata_line("Starlight Corridor"))

    def test_select_ocr_language_tag(self) -> None:
        avail = ["en-GB", "en-US", "zh-Hans-CN", "ja-JP"]
        self.assertEqual(select_ocr_language_tag("auto", avail), "zh-Hans-CN")
        self.assertEqual(select_ocr_language_tag("en", avail), "en-US")
        self.assertEqual(select_ocr_language_tag("ja", avail), "ja-JP")
        self.assertEqual(select_ocr_language_tag("ko", avail), "en-GB")
        self.assertEqual(select_ocr_language_tag("other", avail), "en-US")


class TestMultilangVisionDetection(unittest.TestCase):
    def test_pure_vision_multilang_and_long_labels_and_neutral_white(self) -> None:
        det = ReviewDetector(ocr_worker=None)
        lang_suites = [
            (
                "English",
                ("Local", "Uploaded"),
                {"level": "Stage", "preview": "Preview Information", "image_assets": "Image Assets"},
                {
                    ReviewStatus.NONE: "",
                    ReviewStatus.REVIEWING: "/ Under Review",
                    ReviewStatus.APPROVED: "/ Approved",
                    ReviewStatus.REJECTED: "/ Not Approved",
                },
                (235, 240, 255),
            ),
            (
                "Japanese",
                ("ローカル", "アップロード"),
                {"level": "ステージ", "preview": "プレビュー情報", "image_assets": "画像アセット"},
                {
                    ReviewStatus.NONE: "",
                    ReviewStatus.REVIEWING: "/ 審査中",
                    ReviewStatus.APPROVED: "/ 審査通過",
                    ReviewStatus.REJECTED: "/ 未通過",
                },
                (235, 240, 255),
            ),
            (
                "Korean",
                ("로컬", "업로드"),
                {"level": "스테이지", "preview": "미리보기 정보", "image_assets": "이미지 에셋"},
                {
                    ReviewStatus.NONE: "",
                    ReviewStatus.REVIEWING: "/ 심사 중",
                    ReviewStatus.APPROVED: "/ 심사 통과",
                    ReviewStatus.REJECTED: "/ 미통과",
                },
                (235, 240, 255),
            ),
            (
                "GermanLongPureWhite",
                ("Lokal", "Hochgeladen"),
                {"level": "Level", "preview": "Vorschauinformationen", "image_assets": "Bild-Assets"},
                {
                    ReviewStatus.NONE: "",
                    ReviewStatus.REVIEWING: "/ In Prüfung",
                    ReviewStatus.APPROVED: "/ Genehmigt",
                    ReviewStatus.REJECTED: "/ Abgelehnt",
                },
                (240, 240, 240),  # Pure neutral white must NOT false-trigger REVIEWING
            ),
        ]

        for name, tabs, rlabels, slabels, lcol in lang_suites:
            img = render_synthetic_screen(
                1920,
                1080,
                stage_title=f"Stage ({name})",
                statuses={
                    "level": ReviewStatus.NONE,
                    "preview": ReviewStatus.REVIEWING,
                    "image_assets": ReviewStatus.APPROVED,
                },
                tab_labels=tabs,
                row_labels=rlabels,
                status_labels=slabels,
                label_color=lcol,
            )
            res = det.analyze_frame(img, use_ocr=False, game_language="auto")
            self.assertTrue(res.is_uploaded_page, f"{name}: uploaded check failed")
            self.assertEqual(res.rows["level"].status, ReviewStatus.NONE, f"{name}: level NONE failed")
            self.assertEqual(res.rows["preview"].status, ReviewStatus.REVIEWING, f"{name}: preview REVIEWING failed")
            self.assertEqual(res.rows["image_assets"].status, ReviewStatus.APPROVED, f"{name}: assets APPROVED failed")

            img_rej = render_synthetic_screen(
                1920,
                1080,
                statuses={
                    "level": ReviewStatus.REJECTED,
                    "preview": ReviewStatus.NONE,
                    "image_assets": ReviewStatus.NONE,
                },
                tab_labels=tabs,
                row_labels=rlabels,
                status_labels=slabels,
                label_color=lcol,
            )
            res_rej = det.analyze_frame(img_rej, use_ocr=False, game_language="auto")
            self.assertEqual(res_rej.rows["level"].status, ReviewStatus.REJECTED, f"{name}: level REJECTED failed")
            self.assertEqual(res_rej.rows["preview"].status, ReviewStatus.NONE, f"{name}: preview NONE failed")


class TestVirtualDesktopAndConfigAndOnboarding(unittest.TestCase):
    def test_cloaked_virtual_desktop_capture_and_no_screen_fallback(self) -> None:
        fake_frame = np.full((360, 640, 3), 80, dtype=np.uint8)
        with (
            patch.object(window_capture.win32gui, "IsWindow", return_value=True),
            patch.object(window_capture.win32gui, "IsIconic", return_value=False),
            patch.object(window_capture, "_get_client_screen_rect", return_value=(0, 0, 1920, 1080)),
            patch.object(window_capture, "is_window_cloaked", return_value=True),
            patch.object(window_capture, "_capture_via_print_window_client", return_value=fake_frame),
        ):
            res = window_capture.capture_window_client(12345, mode="auto")
            self.assertEqual(res.status, window_capture.CaptureStatus.OK)
            self.assertTrue(res.is_cloaked)
            self.assertEqual(res.method, "虚拟桌面直采")

        with (
            patch.object(window_capture.win32gui, "IsWindow", return_value=True),
            patch.object(window_capture.win32gui, "IsIconic", return_value=False),
            patch.object(window_capture, "_get_client_screen_rect", return_value=(0, 0, 1920, 1080)),
            patch.object(window_capture, "is_window_cloaked", return_value=True),
            patch.object(window_capture, "_capture_via_print_window_client", return_value=None),
            patch.object(window_capture.ImageGrab, "grab") as mock_grab,
        ):
            res_fail = window_capture.capture_window_client(12345, mode="auto")
            self.assertEqual(res_fail.status, window_capture.CaptureStatus.BLACK_OR_OCCLUDED)
            self.assertTrue(res_fail.is_cloaked)
            self.assertIn("在所有桌面上显示此窗口", res_fail.message)
            mock_grab.assert_not_called()

        w_info = window_capture.WindowInfo(
            hwnd=1,
            title="原神",
            class_name="UnityWndClass",
            process_name="YuanShen.exe",
            client_rect=(0, 0, 1920, 1080),
            is_minimized=False,
            is_foreground=False,
            is_cloaked=True,
        )
        self.assertIn("其他虚拟桌面", w_info.display_label())

    def test_windows_standard_ico_generation(self) -> None:
        png_path = Path(__file__).resolve().parent.parent / "assets" / "app_icon.png"
        self.assertTrue(png_path.exists())
        with tempfile.TemporaryDirectory() as td:
            ico_path = Path(td) / "test.ico"
            build_exe.build_windows_ico_from_png(png_path, ico_path)
            raw = ico_path.read_bytes()
            reserved, typ, count = struct.unpack_from("<HHH", raw, 0)
            self.assertEqual((reserved, typ, count), (0, 1, 7))
            for i in range(6):
                _, _, _, _, _, _, _, off = struct.unpack_from("<BBBBHHII", raw, 6 + i * 16)
                self.assertEqual(raw[off : off + 4], b"\x28\x00\x00\x00", f"Entry {i} must be BMP DIB")
            _, _, _, _, _, _, _, off_last = struct.unpack_from("<BBBBHHII", raw, 6 + 6 * 16)
            self.assertEqual(raw[off_last : off_last + 4], b"\x89PNG", "256px entry must be PNG")
            with Image.open(ico_path) as im:
                self.assertEqual(im.format, "ICO")
                self.assertEqual(im.size, (256, 256))

    def test_wgc_primary_capture_and_uipi_elevation_flag(self) -> None:
        self.assertTrue(wgc_capture.WGC_AVAILABLE)
        fake_frame = np.full((360, 640, 3), 90, dtype=np.uint8)
        with (
            patch.object(window_capture.win32gui, "IsWindow", return_value=True),
            patch.object(window_capture.win32gui, "IsIconic", return_value=False),
            patch.object(window_capture, "_get_client_screen_rect", return_value=(0, 0, 1920, 1080)),
            patch.object(window_capture, "is_window_cloaked", return_value=False),
            patch.object(window_capture, "is_current_process_admin", return_value=False),
            patch.object(window_capture, "is_window_process_elevated", return_value=True),
            patch.object(window_capture, "capture_window_wgc", return_value=fake_frame),
        ):
            res = window_capture.capture_window_client(12345, mode="auto")
            self.assertEqual(res.status, window_capture.CaptureStatus.OK)
            self.assertEqual(res.method, "WGC 穿透直采")
            self.assertFalse(res.needs_elevation)

        # When WGC & PrintWindow fail under UIPI and ImageGrab runs, needs_elevation must be True
        from PIL import Image as PilImage

        fake_pil = PilImage.fromarray(fake_frame)
        with (
            patch.object(window_capture.win32gui, "IsWindow", return_value=True),
            patch.object(window_capture.win32gui, "IsIconic", return_value=False),
            patch.object(window_capture, "_get_client_screen_rect", return_value=(0, 0, 1920, 1080)),
            patch.object(window_capture, "is_window_cloaked", return_value=False),
            patch.object(window_capture, "is_current_process_admin", return_value=False),
            patch.object(window_capture, "is_window_process_elevated", return_value=True),
            patch.object(window_capture, "capture_window_wgc", return_value=None),
            patch.object(window_capture, "_capture_via_print_window_client", return_value=None),
            patch.object(window_capture.ImageGrab, "grab", return_value=fake_pil),
        ):
            res_fb = window_capture.capture_window_client(12345, mode="auto")
            self.assertEqual(res_fb.status, window_capture.CaptureStatus.OK)
            self.assertEqual(res_fb.method, "屏幕捕获")
            self.assertTrue(res_fb.needs_elevation)

        cfg = AppConfig()
        cfg.monitor.capture_mode = "wgc"
        cfg.clamp()
        self.assertEqual(cfg.monitor.capture_mode, "wgc")

        app = _ensure_qt()
        dash = DashboardPage()
        dash.set_elevation_banner_visible(True)
        self.assertFalse(dash.elevation_bar.isHidden())
        dash.set_elevation_banner_visible(False)
        self.assertTrue(dash.elevation_bar.isHidden())
        app.processEvents()
        dash.close()

    def test_smart_capture_exclusion_and_single_instance_replace(self) -> None:
        app = _ensure_qt()
        cfg = AppConfig()
        cfg.monitor.onboarding_completed = True
        cfg.monitor.auto_start_monitoring = False
        cfg.hud.enabled = False
        win = MainWindow(config=cfg)
        self.assertFalse(win._screen_capture_fallback_active)
        self.assertFalse(win.mini_hud._exclude_from_capture)

        # WGC mode keeps capture exclusion False (QQ screenshots work)
        win._on_frame_processed(None, None, None, {}, None, "已上传页签监测中 · WGC 穿透直采 · 25ms")
        self.assertFalse(win._screen_capture_fallback_active)
        self.assertFalse(win.mini_hud._exclude_from_capture)

        # Screen fallback flips exclusion True
        win._on_frame_processed(None, None, None, {}, None, "已上传页签监测中 · 屏幕捕获 · 20ms")
        self.assertTrue(win._screen_capture_fallback_active)
        self.assertTrue(win.mini_hud._exclude_from_capture)

        # Recovering to WGC flips exclusion back to False
        win._on_frame_processed(None, None, None, {}, None, "已上传页签监测中 · WGC 穿透直采 · 22ms")
        self.assertFalse(win._screen_capture_fallback_active)
        self.assertFalse(win.mini_hud._exclude_from_capture)

        win.quit_app()
        app.processEvents()

        # SingleInstanceGuard force_replace test
        srv_name = f"mw_test_replace_{os.getpid()}"
        replaced: list[bool] = []
        g1 = SingleInstanceGuard(srv_name, version="2.0.0")
        self.assertTrue(g1.try_acquire(on_replace=lambda: replaced.append(True)))
        g2 = SingleInstanceGuard(srv_name, version="2.0.0")
        self.assertTrue(g2.try_acquire(force_replace=True))
        app.processEvents()
        g2.release()
        g1.release()

    def test_config_v4_language_and_onboarding_persistence(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "config.json"
            cfg = AppConfig()
            cfg.monitor.game_language = "ja"
            cfg.monitor.onboarding_completed = True
            save_config(cfg, p)
            loaded = load_config(p)
            self.assertEqual(loaded.schema_version, CURRENT_SCHEMA_VERSION)
            self.assertEqual(loaded.monitor.game_language, "ja")
            self.assertTrue(loaded.monitor.onboarding_completed)

            bad = AppConfig.from_dict({"monitor": {"game_language": "invalid_lang"}})
            self.assertEqual(bad.monitor.game_language, "auto")

    def test_onboarding_overlay_steps_and_skip(self) -> None:
        app = _ensure_qt()
        host = QWidget()
        host.resize(960, 640)
        lay = QVBoxLayout(host)
        b1 = QPushButton("Step 1 Target", host)
        b2 = QPushButton("Step 2 Target", host)
        lay.addWidget(b1)
        lay.addWidget(b2)
        host.show()

        outcomes: list[bool] = []
        steps = [
            OnboardingStep(title="S1", body_html="Body 1", target_getter=lambda: b1),
            OnboardingStep(title="S2", body_html="Body 2", target_getter=lambda: b2),
        ]
        ov = OnboardingOverlay(host, steps)
        ov.finished.connect(outcomes.append)
        ov.show()
        self.assertEqual(ov.current_index, 0)
        ov.next_step()
        self.assertEqual(ov.current_index, 1)
        ov.prev_step()
        self.assertEqual(ov.current_index, 0)
        ov.next_step()
        ov.next_step()
        self.assertEqual(outcomes, [True])

        # Test skip path
        outcomes2: list[bool] = []
        ov2 = OnboardingOverlay(host, steps)
        ov2.finished.connect(outcomes2.append)
        ov2.show()
        ov2._skip_btn.click()
        self.assertEqual(outcomes2, [False])
        app.processEvents()
        host.close()


if __name__ == "__main__":
    unittest.main()
