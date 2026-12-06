"""Adaptive layout geometry, ROI calibration offsets, and perceptual hashing."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

import cv2
import numpy as np

from ..core.config import RoiCalibrationConfig


NORM_LEFT_TAB = (0.040, 0.024, 0.180, 0.066)
NORM_RIGHT_TAB = (0.188, 0.024, 0.352, 0.066)
NORM_TOP_BAR_OCR = (0.020, 0.015, 0.370, 0.080)

NORM_STAGE_HEADER = (0.735, 0.155, 0.945, 0.250)
NORM_PANEL_BG = (0.750, 0.680, 0.950, 0.820)
NORM_PUBLISH_BTN = (0.645, 0.918, 0.795, 0.970)

NORM_PANEL_X0 = 0.739
NORM_PANEL_X1 = 0.964
NORM_TEXT_SPAN_X0 = 0.766
NORM_TEXT_SPAN_X1 = 0.930

ROW_SPECS = [
    ("level", "关卡", 0.470, 0.526, 0.788, 0.930),
    ("preview", "预览信息", 0.535, 0.590, 0.804, 0.930),
    ("image_assets", "图片资产", 0.599, 0.655, 0.804, 0.930),
]


@dataclass(frozen=True)
class Box:
    x0: int
    y0: int
    x1: int
    y1: int

    @property
    def width(self) -> int:
        return max(0, self.x1 - self.x0)

    @property
    def height(self) -> int:
        return max(0, self.y1 - self.y0)

    def clip(self, w: int, h: int) -> "Box":
        x0 = max(0, min(w - 1, self.x0))
        y0 = max(0, min(h - 1, self.y0))
        x1 = max(x0 + 1, min(w, self.x1))
        y1 = max(y0 + 1, min(h, self.y1))
        return Box(x0, y0, x1, y1)

    def crop(self, img: np.ndarray) -> np.ndarray:
        h, w = img.shape[:2]
        b = self.clip(w, h)
        return img[b.y0 : b.y1, b.x0 : b.x1]


@dataclass(frozen=True)
class RowLayout:
    key: str
    label: str
    row_box: Box
    status_box: Box
    text_span_box: Box


@dataclass(frozen=True)
class PageLayout:
    width: int
    height: int
    left_tab: Box
    right_tab: Box
    top_bar_ocr: Box
    stage_header: Box
    panel_bg: Box
    publish_btn: Box
    rows_combined: Box
    rows: dict[str, RowLayout]
    snapped_to_borders: bool


def _map_norm_box(norm: tuple[float, float, float, float], w: int, h: int) -> Box:
    nx0, ny0, nx1, ny1 = norm
    aspect = w / float(max(1, h))
    ref_aspect = 16.0 / 9.0

    if 1.70 <= aspect <= 1.85:
        return Box(
            int(round(nx0 * w)),
            int(round(ny0 * h)),
            int(round(nx1 * w)),
            int(round(ny1 * h)),
        ).clip(w, h)

    if aspect > 1.85:
        w_ref = h * ref_aspect
        if nx1 <= 0.5:
            x0 = int(round(nx0 * w_ref))
            x1 = int(round(nx1 * w_ref))
        elif nx0 >= 0.5:
            x0 = int(round(w - (1.0 - nx0) * w_ref))
            x1 = int(round(w - (1.0 - nx1) * w_ref))
        else:
            x0 = int(round(nx0 * w))
            x1 = int(round(nx1 * w))
        return Box(x0, int(round(ny0 * h)), x1, int(round(ny1 * h))).clip(w, h)

    h_ref = w / ref_aspect
    y_off = (h - h_ref) * 0.5
    return Box(
        int(round(nx0 * w)),
        int(round(y_off + ny0 * h_ref)),
        int(round(nx1 * w)),
        int(round(y_off + ny1 * h_ref)),
    ).clip(w, h)


def _locate_adaptive_row_ys(
    img_rgb: np.ndarray,
    panel_x0: int,
    panel_x1: int,
    default_ys: list[tuple[int, int]],
) -> Optional[list[tuple[int, int]]]:
    h, w = img_rgb.shape[:2]
    margin_x = max(4, int(round((panel_x1 - panel_x0) * 0.08)))
    sx0 = max(0, panel_x0 + margin_x)
    sx1 = min(w, panel_x1 - margin_x)
    if sx1 - sx0 < 20:
        return None

    sy0 = max(1, int(round(0.36 * h)))
    sy1 = min(h - 1, int(round(0.76 * h)))
    if sy1 - sy0 < 40:
        return None

    strip = img_rgb[sy0:sy1, sx0:sx1].astype(np.float32)
    row_luma = strip.mean(axis=(1, 2))
    kernel_pad = np.pad(row_luma, 3, mode="edge")
    local_bg = 0.5 * (kernel_pad[:-6] + kernel_pad[6:])
    border_score = row_luma - local_bg

    expected_h = max(12, int(round(0.0555 * h)))
    expected_gap = max(2, int(round(0.009 * h)))
    tol_y = max(6, int(round(0.075 * h)))
    tol_h = max(3, int(round(0.012 * h)))

    default_top = default_ys[0][0]
    best_score = -1e9
    best_boxes: Optional[list[tuple[int, int]]] = None

    search_lo = max(sy0 + 2, default_top - tol_y)
    search_hi = min(sy1 - 3 * expected_h - 2 * expected_gap - 2, default_top + tol_y)
    if search_hi <= search_lo:
        return None

    for y_top in range(search_lo, search_hi + 1):
        for box_h in range(expected_h - tol_h, expected_h + tol_h + 1):
            y1_b = y_top + box_h
            y2_t = y1_b + expected_gap
            y2_b = y2_t + box_h
            y3_t = y2_b + expected_gap
            y3_b = y3_t + box_h
            if y3_b >= sy1 - 1:
                continue

            edges = (y_top, y1_b, y2_t, y2_b, y3_t, y3_b)
            score = sum(
                float(np.max(border_score[max(0, ey - sy0 - 1) : min(len(border_score), ey - sy0 + 2)]))
                for ey in edges
            )
            score -= abs(y_top - default_top) * 0.15
            if score > best_score:
                best_score = score
                best_boxes = [(y_top, y1_b), (y2_t, y2_b), (y3_t, y3_b)]

    if best_boxes is not None and best_score >= 45.0:
        return best_boxes
    return None


def analyze_layout(
    img_rgb: np.ndarray,
    calibration: Optional[RoiCalibrationConfig] = None,
) -> PageLayout:
    """Compute pixel bounding boxes for tabs, stage header, and 3 review rows."""
    h, w = img_rgb.shape[:2]
    left_tab = _map_norm_box(NORM_LEFT_TAB, w, h)
    right_tab = _map_norm_box(NORM_RIGHT_TAB, w, h)
    top_bar_ocr = _map_norm_box(NORM_TOP_BAR_OCR, w, h)
    stage_header = _map_norm_box(NORM_STAGE_HEADER, w, h)
    panel_bg = _map_norm_box(NORM_PANEL_BG, w, h)
    publish_btn = _map_norm_box(NORM_PUBLISH_BTN, w, h)

    dx_norm = calibration.x_offset_ratio if calibration is not None else 0.0
    dy_norm = calibration.y_offset_ratio if calibration is not None else 0.0
    h_scale = calibration.row_height_scale if calibration is not None else 1.0

    panel_box = _map_norm_box((NORM_PANEL_X0 + dx_norm, 0.470, NORM_PANEL_X1 + dx_norm, 0.655), w, h)
    default_rows: list[tuple[int, int]] = []
    mapped_rows: list[tuple[str, str, Box, Box, Box]] = []
    for key, label, ny0, ny1, sx0, sx1 in ROW_SPECS:
        mid_y = 0.5 * (ny0 + ny1) + dy_norm
        half_h = 0.5 * (ny1 - ny0) * h_scale
        rb = _map_norm_box((NORM_PANEL_X0 + dx_norm, mid_y - half_h, NORM_PANEL_X1 + dx_norm, mid_y + half_h), w, h)
        sb = _map_norm_box((sx0 + dx_norm, mid_y - half_h, sx1 + dx_norm, mid_y + half_h), w, h)
        tb = _map_norm_box((NORM_TEXT_SPAN_X0 + dx_norm, mid_y - half_h, NORM_TEXT_SPAN_X1 + dx_norm, mid_y + half_h), w, h)
        default_rows.append((rb.y0, rb.y1))
        mapped_rows.append((key, label, rb, sb, tb))

    snapped = False
    # Only run border snapping when user hasn't explicitly shifted Y far away
    if abs(dy_norm) < 0.005 and abs(h_scale - 1.0) < 0.02:
        snapped_ys = _locate_adaptive_row_ys(img_rgb, panel_box.x0, panel_box.x1, default_rows)
        if snapped_ys is not None:
            snapped = True
            updated: list[tuple[str, str, Box, Box, Box]] = []
            for (key, label, rb, sb, tb), (ny0, ny1) in zip(mapped_rows, snapped_ys):
                new_rb = Box(rb.x0, ny0, rb.x1, ny1).clip(w, h)
                new_sb = Box(sb.x0, ny0, sb.x1, ny1).clip(w, h)
                new_tb = Box(tb.x0, ny0, tb.x1, ny1).clip(w, h)
                updated.append((key, label, new_rb, new_sb, new_tb))
            mapped_rows = updated

    rows_dict = {
        key: RowLayout(key=key, label=label, row_box=rb, status_box=sb, text_span_box=tb)
        for key, label, rb, sb, tb in mapped_rows
    }
    first_rb = mapped_rows[0][2]
    last_rb = mapped_rows[-1][2]
    rows_combined = Box(first_rb.x0, first_rb.y0, first_rb.x1, last_rb.y1).clip(w, h)

    return PageLayout(
        width=w,
        height=h,
        left_tab=left_tab,
        right_tab=right_tab,
        top_bar_ocr=top_bar_ocr,
        stage_header=stage_header,
        panel_bg=panel_bg,
        publish_btn=publish_btn,
        rows_combined=rows_combined,
        rows=rows_dict,
        snapped_to_borders=snapped,
    )


def compute_dhash(img_rgb: np.ndarray, hash_size: int = 8) -> int:
    """Compute a 64-bit difference hash for perceptual comparison."""
    if img_rgb.size == 0:
        return 0
    gray = cv2.cvtColor(img_rgb, cv2.COLOR_RGB2GRAY)
    resized = cv2.resize(gray, (hash_size + 1, hash_size), interpolation=cv2.INTER_AREA)
    diff = resized[:, 1:] > resized[:, :-1]
    val = 0
    for bit in diff.flatten():
        val = (val << 1) | int(bool(bit))
    return val


def hamming_distance(a: int, b: int) -> int:
    return (a ^ b).bit_count()
