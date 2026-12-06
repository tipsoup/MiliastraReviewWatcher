"""Temporal debounce, wait-duration tracker, stage-switch guard, and transition state machine."""

from __future__ import annotations

import datetime
import time
from dataclasses import dataclass
from typing import Optional

from ..vision.layout_analyzer import hamming_distance
from .config import MonitorConfig
from .models import (
    ROW_KEYS,
    ROW_LABELS,
    AlertEvent,
    FrameAnalysis,
    HistoryRecord,
    ReviewStatus,
    StateMachineOutput,
)


@dataclass
class _RowTracker:
    label: str
    candidate: ReviewStatus = ReviewStatus.UNKNOWN
    candidate_streak: int = 0
    confirmed: ReviewStatus = ReviewStatus.UNKNOWN
    seen_reviewing_in_session: bool = False
    reviewing_started_at: Optional[float] = None
    notified_approved: bool = False
    notified_rejected: bool = False
    notified_cleared: bool = False


class ReviewStateMachine:
    """Debounces per-frame detections and emits deduplicated transition & history events."""

    STAGE_SWITCH_HAMMING_THRESHOLD = 14

    def __init__(self, config: MonitorConfig) -> None:
        self.config = config
        self._rows: dict[str, _RowTracker] = {
            key: _RowTracker(label=ROW_LABELS[key]) for key in ROW_KEYS
        }
        self._baseline_stage_fp: Optional[int] = None
        self._candidate_stage_fp: Optional[int] = None
        self._stage_switch_streak: int = 0
        self._off_page_streak: int = 0
        self._last_stage_name: str = ""
        self._all_passed_notified: bool = False

    def update_config(self, config: MonitorConfig) -> None:
        self.config = config

    def reset_baseline(self) -> None:
        for tr in self._rows.values():
            tr.candidate = ReviewStatus.UNKNOWN
            tr.candidate_streak = 0
            tr.confirmed = ReviewStatus.UNKNOWN
            tr.seen_reviewing_in_session = False
            tr.reviewing_started_at = None
            tr.notified_approved = False
            tr.notified_rejected = False
            tr.notified_cleared = False
        self._baseline_stage_fp = None
        self._candidate_stage_fp = None
        self._stage_switch_streak = 0
        self._all_passed_notified = False

    def _rebaseline_from_frame(self, analysis: FrameAnalysis, now_ts: float) -> None:
        for key, tr in self._rows.items():
            rr = analysis.rows.get(key)
            st = rr.status if rr is not None else ReviewStatus.UNKNOWN
            tr.candidate = st
            tr.candidate_streak = 1
            tr.confirmed = st
            is_rev = st == ReviewStatus.REVIEWING
            tr.seen_reviewing_in_session = is_rev
            tr.reviewing_started_at = now_ts if is_rev else None
            tr.notified_approved = False
            tr.notified_rejected = False
            tr.notified_cleared = False
        self._baseline_stage_fp = analysis.stage_fingerprint
        self._candidate_stage_fp = None
        self._stage_switch_streak = 0
        self._all_passed_notified = False

    def _build_output(self, is_uploaded: bool, stage_switched: bool = False) -> StateMachineOutput:
        return StateMachineOutput(
            is_on_uploaded_page=is_uploaded,
            stage_switched=stage_switched,
            confirmed_statuses={k: tr.confirmed for k, tr in self._rows.items()},
            seen_reviewing={k: tr.seen_reviewing_in_session for k, tr in self._rows.items()},
            reviewing_started_at={k: tr.reviewing_started_at for k, tr in self._rows.items()},
        )

    def process(self, analysis: FrameAnalysis) -> StateMachineOutput:
        now_ts = analysis.timestamp if analysis.timestamp > 0 else time.time()

        if not analysis.is_uploaded_page:
            self._off_page_streak += 1
            return self._build_output(is_uploaded=False)

        self._off_page_streak = 0
        if analysis.stage_name:
            self._last_stage_name = analysis.stage_name

        debounce = max(1, int(self.config.debounce_frames))

        # 1. Stage-switch guard
        if self._baseline_stage_fp is None:
            self._baseline_stage_fp = analysis.stage_fingerprint
        elif self.config.reset_on_stage_switch:
            dist = hamming_distance(analysis.stage_fingerprint, self._baseline_stage_fp)
            if dist >= self.STAGE_SWITCH_HAMMING_THRESHOLD:
                if (
                    self._candidate_stage_fp is not None
                    and hamming_distance(analysis.stage_fingerprint, self._candidate_stage_fp) < 8
                ):
                    self._stage_switch_streak += 1
                else:
                    self._candidate_stage_fp = analysis.stage_fingerprint
                    self._stage_switch_streak = 1

                if self._stage_switch_streak >= debounce:
                    self._rebaseline_from_frame(analysis, now_ts)
                    return self._build_output(is_uploaded=True, stage_switched=True)
            else:
                self._candidate_stage_fp = None
                self._stage_switch_streak = 0

        # 2. Per-row debounce & transition detection
        newly_approved: list[tuple[str, _RowTracker, Optional[float]]] = []
        newly_cleared: list[tuple[str, _RowTracker, Optional[float]]] = []
        newly_rejected: list[tuple[str, _RowTracker, Optional[float]]] = []

        for key, tr in self._rows.items():
            rr = analysis.rows.get(key)
            raw_status = rr.status if rr is not None else ReviewStatus.UNKNOWN
            if raw_status == tr.candidate:
                tr.candidate_streak += 1
            else:
                tr.candidate = raw_status
                tr.candidate_streak = 1

            if tr.candidate_streak >= debounce and raw_status != ReviewStatus.UNKNOWN:
                prev_confirmed = tr.confirmed
                tr.confirmed = raw_status

                if raw_status == ReviewStatus.REVIEWING:
                    if not tr.seen_reviewing_in_session or tr.reviewing_started_at is None:
                        tr.reviewing_started_at = now_ts
                    tr.seen_reviewing_in_session = True
                    tr.notified_approved = False
                    tr.notified_rejected = False
                    tr.notified_cleared = False
                    self._all_passed_notified = False
                elif raw_status == ReviewStatus.APPROVED:
                    wait_sec = (
                        max(0.0, now_ts - tr.reviewing_started_at)
                        if tr.reviewing_started_at is not None
                        else None
                    )
                    if (
                        self.config.trigger_mode == "transition"
                        and tr.seen_reviewing_in_session
                        and not tr.notified_approved
                    ):
                        tr.notified_approved = True
                        tr.reviewing_started_at = None
                        newly_approved.append((key, tr, wait_sec))
                    elif self.config.trigger_mode == "any_approved" and not tr.notified_approved:
                        tr.notified_approved = True
                        tr.reviewing_started_at = None
                        newly_approved.append((key, tr, wait_sec))
                elif raw_status == ReviewStatus.NONE:
                    if (
                        self.config.alert_on_reviewing_cleared
                        and prev_confirmed == ReviewStatus.REVIEWING
                        and tr.seen_reviewing_in_session
                        and not tr.notified_cleared
                    ):
                        wait_sec = (
                            max(0.0, now_ts - tr.reviewing_started_at)
                            if tr.reviewing_started_at is not None
                            else None
                        )
                        tr.notified_cleared = True
                        tr.reviewing_started_at = None
                        newly_cleared.append((key, tr, wait_sec))
                elif raw_status == ReviewStatus.REJECTED:
                    if self.config.alert_on_rejected and not tr.notified_rejected:
                        wait_sec = (
                            max(0.0, now_ts - tr.reviewing_started_at)
                            if tr.reviewing_started_at is not None
                            else None
                        )
                        tr.notified_rejected = True
                        tr.reviewing_started_at = None
                        newly_rejected.append((key, tr, wait_sec))

        out = self._build_output(is_uploaded=True)
        stage_label = self._last_stage_name or "当前奇域"
        iso_now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        def _emit(kind: str, entries: list[tuple[str, _RowTracker, Optional[float]]], msg: str) -> None:
            waits = [w for _, _, w in entries if w is not None]
            max_wait = max(waits) if waits else None
            labels = [tr.label for _, tr, _ in entries]
            keys = [k for k, _, _ in entries]
            ev = AlertEvent(
                kind=kind,
                items=labels,
                item_keys=keys,
                stage_name=stage_label,
                message=msg,
                wait_seconds=max_wait,
            )
            out.events.append(ev)
            out.history_records.append(
                HistoryRecord(
                    timestamp_iso=iso_now,
                    stage_name=stage_label,
                    items=labels,
                    kind=kind,
                    wait_seconds=max_wait,
                    message=msg,
                )
            )

        # 3. Trigger evaluation
        if self.config.trigger_mode == "all_passed":
            any_seen_rev = any(tr.seen_reviewing_in_session for tr in self._rows.values())
            any_still_rev = any(tr.confirmed == ReviewStatus.REVIEWING for tr in self._rows.values())
            passed = [
                (k, tr, (max(0.0, now_ts - tr.reviewing_started_at) if tr.reviewing_started_at else None))
                for k, tr in self._rows.items()
                if tr.seen_reviewing_in_session and tr.confirmed == ReviewStatus.APPROVED
            ]
            if any_seen_rev and not any_still_rev and passed and not self._all_passed_notified:
                self._all_passed_notified = True
                for _, tr, _ in passed:
                    tr.notified_approved = True
                    tr.reviewing_started_at = None
                labels = [tr.label for _, tr, _ in passed]
                _emit("approved", passed, f"{stage_label} · {'、'.join(labels)} 已全部审核通过！")
        elif newly_approved:
            labels = [tr.label for _, tr, _ in newly_approved]
            _emit("approved", newly_approved, f"{stage_label} · {'、'.join(labels)} 已审核通过！")

        if newly_cleared:
            labels = [tr.label for _, tr, _ in newly_cleared]
            _emit("cleared", newly_cleared, f"{stage_label} · {'、'.join(labels)} 审核状态已结束（无审核中标记）")

        if newly_rejected:
            labels = [tr.label for _, tr, _ in newly_rejected]
            _emit("rejected", newly_rejected, f"{stage_label} · {'、'.join(labels)} 审核未通过，请查看详情")

        return out
