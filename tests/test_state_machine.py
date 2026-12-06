"""Tests for temporal debounce, wait-duration tracking, stage-switch guard, and history emission."""

import unittest

from src.core.config import MonitorConfig
from src.core.models import FrameAnalysis, ReviewStatus, RowResult
from src.core.state_machine import ReviewStateMachine


def _make_analysis(
    *,
    ts: float = 1000.0,
    is_uploaded: bool = True,
    stage_fp: int = 0x1111111111111111,
    stage_name: str = "你画我猜",
    level: ReviewStatus = ReviewStatus.NONE,
    preview: ReviewStatus = ReviewStatus.NONE,
    image_assets: ReviewStatus = ReviewStatus.NONE,
) -> FrameAnalysis:
    def _rr(k: str, lbl: str, st: ReviewStatus) -> RowResult:
        return RowResult(
            key=k,
            label=lbl,
            status=st,
            confidence=0.95,
            fg_ratio=0.08,
            green_ratio=0.6 if st == ReviewStatus.APPROVED else 0.0,
            red_ratio=0.6 if st == ReviewStatus.REJECTED else 0.0,
            warm_ratio=0.8 if st == ReviewStatus.REVIEWING else 0.0,
            ocr_text="",
            row_bbox=(0, 0, 10, 10),
            status_bbox=(0, 0, 10, 10),
        )

    return FrameAnalysis(
        timestamp=ts,
        is_uploaded_page=is_uploaded,
        page_confidence=0.95 if is_uploaded else 0.1,
        tab_detected="已上传" if is_uploaded else "本地存档",
        stage_name=stage_name,
        stage_fingerprint=stage_fp,
        rows_hash=123,
        publish_button_visible=(preview == ReviewStatus.APPROVED),
        rows={
            "level": _rr("level", "关卡", level),
            "preview": _rr("preview", "预览信息", preview),
            "image_assets": _rr("image_assets", "图片资产", image_assets),
        },
    )


class TestStateMachine(unittest.TestCase):
    def test_debounce_wait_duration_and_history_record(self) -> None:
        cfg = MonitorConfig(debounce_frames=2, trigger_mode="transition")
        sm = ReviewStateMachine(cfg)

        sm.process(_make_analysis(ts=100.0, preview=ReviewStatus.REVIEWING))
        sm.process(_make_analysis(ts=103.0, preview=ReviewStatus.REVIEWING))

        # Single-frame glitch ignored
        self.assertEqual(sm.process(_make_analysis(ts=106.0, preview=ReviewStatus.APPROVED)).events, [])
        self.assertEqual(sm.process(_make_analysis(ts=109.0, preview=ReviewStatus.REVIEWING)).events, [])

        # 2 consecutive APPROVED -> fires once with wait_seconds = 166.0 - 103.0 = 63.0
        self.assertEqual(sm.process(_make_analysis(ts=163.0, preview=ReviewStatus.APPROVED)).events, [])
        out = sm.process(_make_analysis(ts=166.0, preview=ReviewStatus.APPROVED))
        self.assertEqual(len(out.events), 1)
        self.assertEqual(out.events[0].kind, "approved")
        self.assertEqual(out.events[0].items, ["预览信息"])
        self.assertAlmostEqual(out.events[0].wait_seconds or 0.0, 63.0, places=1)
        self.assertEqual(len(out.history_records), 1)
        self.assertEqual(out.history_records[0].stage_name, "你画我猜")

        # Duplicate APPROVED frames do not re-fire
        self.assertEqual(sm.process(_make_analysis(ts=170.0, preview=ReviewStatus.APPROVED)).events, [])

    def test_staggered_multi_row_and_all_passed_mode(self) -> None:
        cfg = MonitorConfig(debounce_frames=2, trigger_mode="all_passed")
        sm = ReviewStateMachine(cfg)

        for t in (10.0, 12.0):
            sm.process(_make_analysis(ts=t, level=ReviewStatus.REVIEWING, preview=ReviewStatus.REVIEWING))

        # Preview passes while level is still reviewing -> should wait in all_passed mode
        for t in (20.0, 22.0):
            out = sm.process(_make_analysis(ts=t, level=ReviewStatus.REVIEWING, preview=ReviewStatus.APPROVED))
            self.assertEqual(out.events, [])

        # Now level also passes -> fires once for both!
        sm.process(_make_analysis(ts=30.0, level=ReviewStatus.APPROVED, preview=ReviewStatus.APPROVED))
        out_final = sm.process(_make_analysis(ts=32.0, level=ReviewStatus.APPROVED, preview=ReviewStatus.APPROVED))
        self.assertEqual(len(out_final.events), 1)
        self.assertEqual(set(out_final.events[0].items), {"关卡", "预览信息"})

    def test_stage_switch_prevents_false_alarm(self) -> None:
        cfg = MonitorConfig(debounce_frames=2, trigger_mode="transition", reset_on_stage_switch=True)
        sm = ReviewStateMachine(cfg)

        for t in (1.0, 2.0):
            sm.process(_make_analysis(ts=t, stage_fp=0x0000000000000000, preview=ReviewStatus.REVIEWING))

        o1 = sm.process(_make_analysis(ts=3.0, stage_fp=0xFFFFFFFFFFFFFFFF, preview=ReviewStatus.APPROVED))
        self.assertEqual(o1.events, [])
        o2 = sm.process(_make_analysis(ts=4.0, stage_fp=0xFFFFFFFFFFFFFFFF, preview=ReviewStatus.APPROVED))
        self.assertTrue(o2.stage_switched)
        self.assertEqual(o2.events, [])

    def test_cleared_and_rejected_events(self) -> None:
        cfg = MonitorConfig(
            debounce_frames=1,
            trigger_mode="transition",
            alert_on_reviewing_cleared=True,
            alert_on_rejected=True,
        )
        sm = ReviewStateMachine(cfg)

        sm.process(_make_analysis(ts=10.0, image_assets=ReviewStatus.REVIEWING))
        o_clr = sm.process(_make_analysis(ts=20.0, image_assets=ReviewStatus.NONE))
        self.assertEqual(len(o_clr.events), 1)
        self.assertEqual(o_clr.events[0].kind, "cleared")

        sm.process(_make_analysis(ts=30.0, level=ReviewStatus.REVIEWING))
        o_rej = sm.process(_make_analysis(ts=45.0, level=ReviewStatus.REJECTED))
        self.assertEqual(len(o_rej.events), 1)
        self.assertEqual(o_rej.events[0].kind, "rejected")


if __name__ == "__main__":
    unittest.main()
