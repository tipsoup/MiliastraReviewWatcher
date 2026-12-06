"""Privacy-safe procedural Miliastra Wonderland UI renderer for automated vision & OCR tests."""

from __future__ import annotations

from pathlib import Path
from typing import Optional

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from src.core.models import ReviewStatus
from src.vision.layout_analyzer import (
    NORM_LEFT_TAB,
    NORM_PANEL_X0,
    NORM_PANEL_X1,
    NORM_PUBLISH_BTN,
    NORM_RIGHT_TAB,
    NORM_STAGE_HEADER,
    ROW_SPECS,
)


def _load_cjk_font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for candidate in (
        Path(r"C:\Windows\Fonts\msyh.ttc"),
        Path(r"C:\Windows\Fonts\msyhbd.ttc"),
        Path(r"C:\Windows\Fonts\simhei.ttf"),
    ):
        if candidate.exists():
            try:
                return ImageFont.truetype(str(candidate), size)
            except Exception:
                pass
    return ImageFont.load_default()


def render_synthetic_screen(
    width: int = 1920,
    height: int = 1080,
    *,
    active_tab: str = "uploaded",  # "uploaded" | "local"
    stage_title: str = "你画我猜：矩阵测试",
    statuses: Optional[dict[str, ReviewStatus]] = None,
    hover_row: Optional[str] = None,
    publish_visible: Optional[bool] = None,
    tab_labels: tuple[str, str] = ("本地存档", "已上传"),
    row_labels: Optional[dict[str, str]] = None,
    status_labels: Optional[dict[ReviewStatus, str]] = None,
    publish_label: str = "发布",
    label_color: tuple[int, int, int] = (235, 240, 255),
) -> np.ndarray:
    """Render a realistic synthetic Miliastra Wonderland screen for testing."""
    row_statuses = {
        "level": ReviewStatus.NONE,
        "preview": ReviewStatus.NONE,
        "image_assets": ReviewStatus.NONE,
    }
    if statuses:
        row_statuses.update(statuses)

    if publish_visible is None:
        publish_visible = any(s == ReviewStatus.APPROVED for s in row_statuses.values())

    # Base deep-blue gradient background
    img = Image.new("RGB", (width, height), (28, 36, 98))
    draw = ImageDraw.Draw(img)

    # Aspect-ratio-aware virtual 16:9 mapping matching game UI anchoring
    aspect = width / float(max(1, height))
    ref_aspect = 16.0 / 9.0
    if 1.70 <= aspect <= 1.85:
        def _box(nx0: float, ny0: float, nx1: float, ny1: float) -> tuple[int, int, int, int]:
            return (int(nx0 * width), int(ny0 * height), int(nx1 * width), int(ny1 * height))
    elif aspect > 1.85:
        w_ref = height * ref_aspect
        def _box(nx0: float, ny0: float, nx1: float, ny1: float) -> tuple[int, int, int, int]:
            if nx1 <= 0.5:
                x0, x1 = int(nx0 * w_ref), int(nx1 * w_ref)
            elif nx0 >= 0.5:
                x0, x1 = int(width - (1.0 - nx0) * w_ref), int(width - (1.0 - nx1) * w_ref)
            else:
                x0, x1 = int(nx0 * width), int(nx1 * width)
            return (x0, int(ny0 * height), x1, int(ny1 * height))
    else:
        h_ref = width / ref_aspect
        y_off = (height - h_ref) * 0.5
        def _box(nx0: float, ny0: float, nx1: float, ny1: float) -> tuple[int, int, int, int]:
            return (int(nx0 * width), int(y_off + ny0 * h_ref), int(nx1 * width), int(y_off + ny1 * h_ref))

    font_tab = _load_cjk_font(max(14, int(height * 0.022)))
    font_title = _load_cjk_font(max(16, int(height * 0.026)))
    font_row = _load_cjk_font(max(13, int(height * 0.020)))

    # Top tabs
    lt = _box(*NORM_LEFT_TAB)
    rt = _box(*NORM_RIGHT_TAB)
    left_tab_txt, right_tab_txt = tab_labels
    if active_tab == "local":
        draw.rounded_rectangle(lt, radius=16, fill=(242, 245, 250))
        draw.text((lt[0] + 22, lt[1] + 6), left_tab_txt, fill=(35, 42, 72), font=font_tab)
        draw.text((rt[0] + 28, rt[1] + 6), right_tab_txt, fill=(210, 218, 242), font=font_tab)
    else:
        draw.text((lt[0] + 22, lt[1] + 6), left_tab_txt, fill=(210, 218, 242), font=font_tab)
        draw.rounded_rectangle(rt, radius=16, fill=(242, 245, 250))
        draw.text((rt[0] + 28, rt[1] + 6), right_tab_txt, fill=(35, 42, 72), font=font_tab)

    # Right detail panel
    panel = _box(0.725, 0.115, 0.978, 0.860)
    draw.rounded_rectangle(panel, radius=12, fill=(58, 69, 132))

    # Stage header
    hdr = _box(*NORM_STAGE_HEADER)
    draw.text((hdr[0], hdr[1] + 4), stage_title, fill=(242, 245, 255), font=font_title)

    # 3 stacked rows
    default_suffix = {
        ReviewStatus.NONE: ("", None),
        ReviewStatus.REVIEWING: ("/ 审核中", (185, 170, 145)),
        ReviewStatus.APPROVED: ("/ 审核通过", (135, 210, 88)),
        ReviewStatus.REJECTED: ("/ 审核未通过", (230, 82, 82)),
    }
    status_suffix = {}
    for st_key, (txt, col) in default_suffix.items():
        custom_txt = status_labels.get(st_key, txt) if status_labels else txt
        status_suffix[st_key] = (custom_txt, col)

    for key, label, ny0, ny1, sx0, sx1 in ROW_SPECS:
        rb = _box(NORM_PANEL_X0, ny0, NORM_PANEL_X1, ny1)
        is_hover = hover_row == key
        fill_col = (84, 92, 136) if is_hover else (67, 72, 110)
        border_col = (155, 165, 205) if is_hover else (112, 120, 168)
        draw.rectangle(rb, fill=fill_col, outline=border_col, width=2)

        row_h = rb[3] - rb[1]
        text_y = rb[1] + max(4, int(row_h * 0.24))
        label_x = rb[0] + max(10, int(rb[2] - rb[0]) * 0.08)
        row_txt = row_labels.get(key, label) if row_labels else label
        draw.text((label_x, text_y), row_txt, fill=label_color, font=font_row)

        st = row_statuses.get(key, ReviewStatus.NONE)
        suffix, col = status_suffix.get(st, ("", None))
        if suffix and col is not None:
            sb = _box(sx0, ny0, sx1, ny1)
            est_end_x = int(label_x + len(row_txt) * max(7, int(height * 0.011)))
            draw_x = max(sb[0] + 4, min(rb[2] - 90, est_end_x))
            draw.text((draw_x, text_y), suffix, fill=col, font=font_row)

    # Bottom publish button
    if publish_visible:
        pb = _box(*NORM_PUBLISH_BTN)
        draw.rounded_rectangle(pb, radius=18, fill=(242, 244, 248))
        draw.text((pb[0] + 50, pb[1] + 8), publish_label, fill=(45, 52, 78), font=font_tab)

    return np.array(img, dtype=np.uint8)
