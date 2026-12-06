"""Multi-signal fusion detector combining layout geometry, color/chroma, and WinRT OCR."""

from __future__ import annotations

import re
import time
from typing import Optional

import cv2
import numpy as np

from ..core.config import RoiCalibrationConfig
from ..core.models import FrameAnalysis, ReviewStatus, RowResult
from .layout_analyzer import PageLayout, RowLayout, analyze_layout, compute_dhash, hamming_distance
from .multilang import is_stage_metadata_line, matches_uploaded_top_bar, parse_multilang_status
from .ocr_worker import OcrLine, WinRTOcrWorker


def _white_ratio(patch_rgb: np.ndarray, threshold: int = 215) -> float:
    if patch_rgb.size == 0:
        return 0.0
    mask = (
        (patch_rgb[:, :, 0] > threshold)
        & (patch_rgb[:, :, 1] > threshold)
        & (patch_rgb[:, :, 2] > threshold)
    )
    return float(mask.mean())


def _is_indigo_panel(patch_rgb: np.ndarray) -> bool:
    if patch_rgb.size == 0:
        return False
    med = np.median(patch_rgb.reshape(-1, 3), axis=0)
    r, g, b = float(med[0]), float(med[1]), float(med[2])
    mean_v = (r + g + b) / 3.0
    return (b > r + 12.0) and (b > g + 12.0) and (35.0 <= mean_v <= 170.0)


def _classify_row(
    img_rgb: np.ndarray,
    row_layout: RowLayout,
    ocr_text: str,
) -> RowResult:
    sb = row_layout.status_box
    rb = row_layout.row_box
    tb = row_layout.text_span_box
    crop = tb.crop(img_rgb)
    ch, cw = crop.shape[:2]

    ty0 = max(0, int(round(ch * 0.20)))
    ty1 = max(ty0 + 1, int(round(ch * 0.80)))
    zone = crop[ty0:ty1, :]

    bg_top = crop[max(0, int(round(ch * 0.05))) : max(2, int(round(ch * 0.16))), :]
    bg_right = zone[:, max(0, int(round(cw * 0.88))) :]
    bg_samples = []
    if bg_top.size > 0:
        bg_samples.append(bg_top.reshape(-1, 3))
    if bg_right.size > 0:
        bg_samples.append(bg_right.reshape(-1, 3))
    if bg_samples:
        bg_rgb = np.median(np.vstack(bg_samples), axis=0)
    else:
        bg_rgb = np.array([67.0, 72.0, 108.0])

    dist = np.linalg.norm(zone.astype(np.float32) - bg_rgb.astype(np.float32), axis=2)
    fg_mask = dist > 30.0
    fg_count = int(fg_mask.sum())

    hsv = cv2.cvtColor(zone, cv2.COLOR_RGB2HSV)
    r = zone[:, :, 0].astype(np.int16)
    g = zone[:, :, 1].astype(np.int16)
    b = zone[:, :, 2].astype(np.int16)

    green_mask = (
        fg_mask
        & (hsv[:, :, 0] >= 35)
        & (hsv[:, :, 0] <= 78)
        & (hsv[:, :, 1] >= 50)
        & (hsv[:, :, 2] >= 95)
        & ((g - r) >= 15)
        & ((g - b) >= 25)
    )
    red_mask = (
        fg_mask
        & ((hsv[:, :, 0] <= 14) | (hsv[:, :, 0] >= 166))
        & (hsv[:, :, 1] >= 70)
        & (hsv[:, :, 2] >= 115)
        & ((r - g) >= 25)
        & ((r - b) >= 25)
    )
    amber_mask = (
        fg_mask
        & (~green_mask)
        & (~red_mask)
        & (hsv[:, :, 2] >= 90)
        & (hsv[:, :, 1] <= 135)
        & (((r - b) >= 4) | (((r - b) >= -4) & (b < 195)))
    )

    green_cnt = int(green_mask.sum())
    red_cnt = int(red_mask.sum())
    amber_cnt = int(amber_mask.sum())
    status_px = green_cnt + red_cnt + amber_cnt
    denom = float(max(1, status_px))

    green_ratio = green_cnt / denom if status_px > 0 else 0.0
    red_ratio = red_cnt / denom if status_px > 0 else 0.0
    warm_ratio = amber_cnt / denom if status_px > 0 else 0.0
    zone_px = max(1, zone.shape[0] * zone.shape[1])
    status_area_ratio = status_px / float(zone_px)

    min_px = max(12, int(round(ch * 0.42)))
    ocr_hint = parse_multilang_status(ocr_text)

    status = ReviewStatus.UNKNOWN
    confidence = 0.5

    if (red_cnt >= min_px and red_ratio >= 0.40) or (
        ocr_hint == ReviewStatus.REJECTED
        and (red_cnt >= max(6, min_px // 2) or status_px >= max(6, min_px // 2))
    ):
        status = ReviewStatus.REJECTED
        confidence = 0.96 if (red_cnt >= min_px and ocr_hint == ReviewStatus.REJECTED) else 0.88
    elif (green_cnt >= min_px and green_ratio >= 0.40) or (
        ocr_hint == ReviewStatus.APPROVED and green_cnt >= max(6, min_px // 2)
    ):
        status = ReviewStatus.APPROVED
        confidence = 0.98 if ocr_hint == ReviewStatus.APPROVED else 0.91
    elif (
        amber_cnt >= min_px
        and green_cnt < max(8, min_px // 2)
        and red_cnt < max(8, min_px // 2)
    ) or (
        ocr_hint == ReviewStatus.REVIEWING
        and (amber_cnt >= max(5, min_px // 3) or fg_count >= min_px)
    ):
        status = ReviewStatus.REVIEWING
        confidence = 0.95 if ocr_hint == ReviewStatus.REVIEWING else 0.87
    elif ocr_hint is not None and fg_count >= max(10, min_px // 2):
        status = ocr_hint
        confidence = 0.78
    elif status_px < max(8, min_px // 2):
        status = ReviewStatus.NONE
        confidence = 0.96

    return RowResult(
        key=row_layout.key,
        label=row_layout.label,
        status=status,
        confidence=confidence,
        fg_ratio=status_area_ratio,
        green_ratio=green_ratio,
        red_ratio=red_ratio,
        warm_ratio=warm_ratio,
        ocr_text=ocr_text,
        row_bbox=(rb.x0, rb.y0, rb.x1, rb.y1),
        status_bbox=(sb.x0, sb.y0, sb.x1, sb.y1),
    )


class ReviewDetector:
    """Per-frame detector combining layout, local color contrast, and WinRT OCR."""

    def __init__(self, ocr_worker: Optional[WinRTOcrWorker] = None) -> None:
        self.ocr_worker = ocr_worker
        self._last_rows_hash: Optional[int] = None
        self._last_stage_fp: Optional[int] = None
        self._last_row_ocr: dict[str, str] = {}
        self._last_stage_name: str = ""
        self._ticks_since_ocr: int = 0

    def reset_cache(self) -> None:
        self._last_rows_hash = None
        self._last_stage_fp = None
        self._last_row_ocr = {}
        self._last_stage_name = ""
        self._ticks_since_ocr = 0

    def refresh_stage_name(
        self,
        img_rgb: np.ndarray,
        calibration: Optional[RoiCalibrationConfig] = None,
    ) -> str:
        """Unconditionally perform fresh OCR on the right-panel stage header."""
        if self.ocr_worker is None or img_rgb is None or img_rgb.size == 0:
            return self._last_stage_name
        layout = analyze_layout(img_rgb, calibration=calibration)
        hdr_lines = self.ocr_worker.recognize_rgb(layout.stage_header.crop(img_rgb), min_height=110, pad=10)
        if hdr_lines:
            title_candidates = [
                l.text.strip()
                for l in hdr_lines
                if not is_stage_metadata_line(l.text)
            ]
            raw_stage = title_candidates[0] if title_candidates else hdr_lines[0].text.strip()
            stage_name = re.sub(
                r"(?<=[\u4e00-\u9fff：:，,。！？])\s+(?=[\u4e00-\u9fff：:，,。！？])",
                "",
                raw_stage,
            )
            if stage_name:
                self._last_stage_name = stage_name
        return self._last_stage_name

    def analyze_frame(
        self,
        img_rgb: np.ndarray,
        use_ocr: bool = True,
        ocr_heartbeat_ticks: int = 10,
        calibration: Optional[RoiCalibrationConfig] = None,
        game_language: str = "auto",
    ) -> FrameAnalysis:
        now = time.time()
        if img_rgb is None or img_rgb.size == 0 or img_rgb.ndim != 3:
            return FrameAnalysis(
                timestamp=now,
                is_uploaded_page=False,
                page_confidence=0.0,
                tab_detected="无效画面",
                stage_name="",
                stage_fingerprint=0,
                rows_hash=0,
                publish_button_visible=False,
                notes="空画面",
            )

        layout: PageLayout = analyze_layout(img_rgb, calibration=calibration)

        left_w = _white_ratio(layout.left_tab.crop(img_rgb))
        right_w = _white_ratio(layout.right_tab.crop(img_rgb))
        indigo_ok = _is_indigo_panel(layout.panel_bg.crop(img_rgb))

        tab_detected = "未知页面"
        page_conf = 0.0
        is_uploaded = False

        if right_w >= 0.55 and left_w <= 0.32 and indigo_ok:
            is_uploaded = True
            tab_detected = "已上传"
            page_conf = 0.92
        elif left_w >= 0.55 and right_w <= 0.32:
            tab_detected = "本地存档"
            page_conf = 0.15
        elif indigo_ok and right_w > left_w + 0.25:
            is_uploaded = True
            tab_detected = "已上传"
            page_conf = 0.72

        rows_crop = layout.rows_combined.crop(img_rgb)
        rows_hash = compute_dhash(rows_crop, hash_size=16)
        stage_fp = compute_dhash(layout.stage_header.crop(img_rgb))
        pub_visible = _white_ratio(layout.publish_btn.crop(img_rgb), threshold=220) >= 0.55

        stage_changed = (
            self._last_stage_fp is not None
            and hamming_distance(stage_fp, self._last_stage_fp) >= 8
        )
        if stage_changed:
            self._last_stage_name = ""

        ocr_used = False
        row_ocr_texts: dict[str, str] = dict(self._last_row_ocr)
        stage_name = self._last_stage_name

        need_ocr = (
            use_ocr
            and self.ocr_worker is not None
            and is_uploaded
            and (
                self._last_rows_hash is None
                or rows_hash != self._last_rows_hash
                or stage_changed
                or self._ticks_since_ocr >= ocr_heartbeat_ticks
            )
        )

        if need_ocr and self.ocr_worker is not None:
            ocr_used = True
            self._ticks_since_ocr = 0
            top_lines = self.ocr_worker.recognize_rgb(layout.top_bar_ocr.crop(img_rgb))
            top_joined = " ".join(l.text for l in top_lines)
            if matches_uploaded_top_bar(top_joined):
                page_conf = min(0.99, page_conf + 0.06)

            row_lines: list[OcrLine] = self.ocr_worker.recognize_rgb(rows_crop, min_height=180, pad=14)
            new_row_ocr: dict[str, list[str]] = {k: [] for k in layout.rows}
            ry_base = layout.rows_combined.y0
            for ln in row_lines:
                cy = ry_base + ln.y + ln.h * 0.5
                for k, rl in layout.rows.items():
                    if rl.row_box.y0 - 4 <= cy <= rl.row_box.y1 + 4:
                        new_row_ocr[k].append(ln.text)
                        break
            row_ocr_texts = {k: " ".join(v).strip() for k, v in new_row_ocr.items()}

            hdr_lines = self.ocr_worker.recognize_rgb(layout.stage_header.crop(img_rgb), min_height=110, pad=10)
            if hdr_lines:
                title_candidates = [
                    l.text.strip()
                    for l in hdr_lines
                    if not is_stage_metadata_line(l.text)
                ]
                raw_stage = title_candidates[0] if title_candidates else hdr_lines[0].text.strip()
                stage_name = re.sub(
                    r"(?<=[\u4e00-\u9fff：:，,。！？])\s+(?=[\u4e00-\u9fff：:，,。！？])",
                    "",
                    raw_stage,
                )

            self._last_rows_hash = rows_hash
            self._last_stage_fp = stage_fp
            self._last_row_ocr = dict(row_ocr_texts)
            self._last_stage_name = stage_name
        else:
            self._ticks_since_ocr += 1

        row_results: dict[str, RowResult] = {}
        for k, rl in layout.rows.items():
            row_results[k] = _classify_row(img_rgb, rl, row_ocr_texts.get(k, ""))

        notes = ""
        if not is_uploaded:
            notes = f"当前不在「已上传」页签（识别为：{tab_detected}）"

        return FrameAnalysis(
            timestamp=now,
            is_uploaded_page=is_uploaded,
            page_confidence=page_conf,
            tab_detected=tab_detected,
            stage_name=stage_name,
            stage_fingerprint=stage_fp,
            rows_hash=rows_hash,
            publish_button_visible=pub_visible,
            rows=row_results,
            ocr_used=ocr_used,
            snapped_to_borders=layout.snapped_to_borders,
            notes=notes,
        )


def render_debug_overlay(
    img_rgb: np.ndarray,
    analysis: FrameAnalysis,
    calibration: Optional[RoiCalibrationConfig] = None,
) -> np.ndarray:
    """Draw non-destructive translucent detection regions onto a copy of the frame."""
    vis = img_rgb.copy()
    layout = analyze_layout(img_rgb, calibration=calibration)

    tab_color = (140, 240, 120) if analysis.is_uploaded_page else (255, 165, 80)
    lt = layout.right_tab
    cv2.rectangle(vis, (lt.x0, lt.y0), (lt.x1, lt.y1), tab_color, 2)

    status_colors = {
        ReviewStatus.NONE: (130, 145, 190),
        ReviewStatus.REVIEWING: (240, 200, 95),
        ReviewStatus.APPROVED: (150, 238, 95),
        ReviewStatus.REJECTED: (255, 95, 95),
        ReviewStatus.UNKNOWN: (175, 175, 185),
    }

    overlay = vis.copy()
    for rr in analysis.rows.values():
        sx0, sy0, sx1, sy1 = rr.status_bbox
        col = status_colors.get(rr.status, (180, 180, 180))
        cv2.rectangle(overlay, (sx0, sy0), (sx1, sy1), col, -1)
    cv2.addWeighted(overlay, 0.14, vis, 0.86, 0, vis)

    for rr in analysis.rows.values():
        x0, y0, x1, y1 = rr.row_bbox
        sx0, sy0, sx1, sy1 = rr.status_bbox
        col = status_colors.get(rr.status, (200, 200, 200))
        cv2.rectangle(vis, (x0, y0), (x1, y1), col, 2)
        cv2.rectangle(vis, (sx0, sy0), (sx1, sy1), col, 1)

    return vis
