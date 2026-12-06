"""Shared domain models for Miliastra Review Watcher."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Optional


class ReviewStatus(str, Enum):
    NONE = "none"
    REVIEWING = "reviewing"
    APPROVED = "approved"
    REJECTED = "rejected"
    UNKNOWN = "unknown"

    def zh_label(self) -> str:
        return {
            ReviewStatus.NONE: "无审核标记",
            ReviewStatus.REVIEWING: "审核中",
            ReviewStatus.APPROVED: "审核通过",
            ReviewStatus.REJECTED: "审核未通过",
            ReviewStatus.UNKNOWN: "未知状态",
        }[self]


ROW_KEYS = ("level", "preview", "image_assets")
ROW_LABELS = {
    "level": "关卡",
    "preview": "预览信息",
    "image_assets": "图片资产",
}


@dataclass
class RowResult:
    key: str
    label: str
    status: ReviewStatus
    confidence: float
    fg_ratio: float
    green_ratio: float
    red_ratio: float
    warm_ratio: float
    ocr_text: str
    row_bbox: tuple[int, int, int, int]
    status_bbox: tuple[int, int, int, int]


@dataclass
class FrameAnalysis:
    timestamp: float
    is_uploaded_page: bool
    page_confidence: float
    tab_detected: str
    stage_name: str
    stage_fingerprint: int
    rows_hash: int
    publish_button_visible: bool
    rows: dict[str, RowResult] = field(default_factory=dict)
    ocr_used: bool = False
    snapped_to_borders: bool = False
    notes: str = ""


@dataclass
class AlertEvent:
    kind: str  # "approved" | "cleared" | "rejected"
    items: list[str]
    item_keys: list[str]
    stage_name: str
    message: str
    wait_seconds: Optional[float] = None


@dataclass
class HistoryRecord:
    timestamp_iso: str
    stage_name: str
    items: list[str]
    kind: str  # "approved" | "cleared" | "rejected"
    wait_seconds: Optional[float]
    message: str


@dataclass
class StateMachineOutput:
    events: list[AlertEvent] = field(default_factory=list)
    history_records: list[HistoryRecord] = field(default_factory=list)
    stage_switched: bool = False
    confirmed_statuses: dict[str, ReviewStatus] = field(default_factory=dict)
    seen_reviewing: dict[str, bool] = field(default_factory=dict)
    reviewing_started_at: dict[str, Optional[float]] = field(default_factory=dict)
    is_on_uploaded_page: bool = False


@dataclass
class SessionStats:
    started_at: float = 0.0
    frames_captured: int = 0
    ocr_calls: int = 0
    alerts_fired: int = 0
    last_latency_ms: float = 0.0
