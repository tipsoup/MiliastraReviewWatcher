"""Detector tests using procedural synthetic UI, WinRT OCR, ROI calibration, and optional local regression."""

import unittest
from pathlib import Path

import numpy as np
from PIL import Image

from src.core.config import RoiCalibrationConfig
from src.core.models import ReviewStatus
from src.vision.detector import ReviewDetector
from src.vision.ocr_worker import WinRTOcrWorker
from tests.synthetic_ui import render_synthetic_screen


PRIVATE_FIXTURES = Path(__file__).resolve().parent.parent / ".local" / "private_fixtures"


class TestDetector(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.ocr_worker = WinRTOcrWorker()
        cls.ocr_ok = cls.ocr_worker.ensure_started()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.ocr_worker.close()

    def test_synthetic_vision_only_all_states_and_hover(self) -> None:
        det = ReviewDetector(ocr_worker=None)

        img_mix = render_synthetic_screen(
            1920,
            1080,
            statuses={
                "level": ReviewStatus.REVIEWING,
                "preview": ReviewStatus.APPROVED,
                "image_assets": ReviewStatus.REJECTED,
            },
            hover_row="preview",
        )
        res = det.analyze_frame(img_mix, use_ocr=False)
        self.assertTrue(res.is_uploaded_page)
        self.assertEqual(res.tab_detected, "已上传")
        self.assertTrue(res.publish_button_visible)
        self.assertEqual(res.rows["level"].status, ReviewStatus.REVIEWING)
        self.assertEqual(res.rows["preview"].status, ReviewStatus.APPROVED)
        self.assertEqual(res.rows["image_assets"].status, ReviewStatus.REJECTED)

    def test_synthetic_with_winrt_ocr(self) -> None:
        if not self.ocr_ok:
            self.skipTest("WinRT OCR unavailable")
        det = ReviewDetector(ocr_worker=self.ocr_worker)

        img_rev = render_synthetic_screen(
            1920,
            1080,
            stage_title="你画我猜：矩阵测试",
            statuses={"preview": ReviewStatus.REVIEWING},
            publish_visible=False,
        )
        r0 = det.analyze_frame(img_rev, use_ocr=True)
        self.assertTrue(r0.ocr_used)
        self.assertTrue(r0.is_uploaded_page)
        self.assertFalse(r0.publish_button_visible)
        self.assertEqual(r0.rows["preview"].status, ReviewStatus.REVIEWING)
        self.assertIn("你画我猜", r0.stage_name)

        img_app = render_synthetic_screen(
            1920,
            1080,
            stage_title="你画我猜：矩阵测试",
            statuses={"preview": ReviewStatus.APPROVED},
            publish_visible=True,
        )
        r1 = det.analyze_frame(img_app, use_ocr=True)
        self.assertTrue(r1.ocr_used)
        self.assertEqual(r1.rows["preview"].status, ReviewStatus.APPROVED)

        # Force fresh stage-name OCR on a different stage title
        img_other = render_synthetic_screen(
            1920,
            1080,
            stage_title="云端秘境：第二期",
            statuses={"preview": ReviewStatus.APPROVED},
        )
        refreshed = det.refresh_stage_name(img_other)
        self.assertIn("云端秘境", refreshed)

    def test_aspect_ratios_and_roi_calibration(self) -> None:
        det = ReviewDetector(ocr_worker=None)
        for wh in [(1280, 720), (2560, 1440), (2560, 1080), (1920, 1200)]:
            im = render_synthetic_screen(
                wh[0],
                wh[1],
                statuses={"level": ReviewStatus.NONE, "preview": ReviewStatus.APPROVED, "image_assets": ReviewStatus.REVIEWING},
            )
            res = det.analyze_frame(im, use_ocr=False)
            self.assertTrue(res.is_uploaded_page, f"Failed page check on {wh}")
            self.assertEqual(res.rows["level"].status, ReviewStatus.NONE, f"Failed level on {wh}")
            self.assertEqual(res.rows["preview"].status, ReviewStatus.APPROVED, f"Failed preview on {wh}")
            self.assertEqual(res.rows["image_assets"].status, ReviewStatus.REVIEWING, f"Failed assets on {wh}")

        # Verify ROI calibration config applies cleanly
        cal = RoiCalibrationConfig(x_offset_ratio=0.0, y_offset_ratio=0.0, row_height_scale=1.02)
        im_1080 = render_synthetic_screen(1920, 1080, statuses={"preview": ReviewStatus.APPROVED})
        res_cal = det.analyze_frame(im_1080, use_ocr=False, calibration=cal)
        self.assertEqual(res_cal.rows["preview"].status, ReviewStatus.APPROVED)

    def test_wrong_tab_and_black_frame(self) -> None:
        det = ReviewDetector(ocr_worker=None)
        local_tab = render_synthetic_screen(1920, 1080, active_tab="local")
        res_local = det.analyze_frame(local_tab, use_ocr=False)
        self.assertFalse(res_local.is_uploaded_page)
        self.assertEqual(res_local.tab_detected, "本地存档")

        black = np.zeros((1080, 1920, 3), dtype=np.uint8)
        res_black = det.analyze_frame(black, use_ocr=False)
        self.assertFalse(res_black.is_uploaded_page)

    def test_optional_local_private_fixtures_regression(self) -> None:
        rev_p = PRIVATE_FIXTURES / "reviewing_preview.jpg"
        app_p = PRIVATE_FIXTURES / "approved_preview.jpg"
        if not (rev_p.exists() and app_p.exists()):
            self.skipTest("Optional local-only fixtures not present")

        det = ReviewDetector(ocr_worker=None)
        with Image.open(rev_p) as im0:
            r0 = det.analyze_frame(np.array(im0.convert("RGB")), use_ocr=False)
        with Image.open(app_p) as im1:
            r1 = det.analyze_frame(np.array(im1.convert("RGB")), use_ocr=False)

        self.assertTrue(r0.is_uploaded_page)
        self.assertEqual(r0.rows["preview"].status, ReviewStatus.REVIEWING)
        self.assertTrue(r1.is_uploaded_page)
        self.assertEqual(r1.rows["preview"].status, ReviewStatus.APPROVED)


if __name__ == "__main__":
    unittest.main()
