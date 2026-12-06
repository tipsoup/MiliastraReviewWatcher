"""Persistent review event history store with atomic JSON save and CSV export."""

from __future__ import annotations

import csv
import json
import os
import tempfile
from dataclasses import asdict
from pathlib import Path
from typing import Optional

from ..infra.paths import get_history_path
from .models import HistoryRecord


MAX_HISTORY_RECORDS = 500


def format_duration(seconds: Optional[float]) -> str:
    if seconds is None or seconds < 0:
        return "—"
    total = int(round(seconds))
    hrs, rem = divmod(total, 3600)
    mins, secs = divmod(rem, 60)
    if hrs > 0:
        return f"{hrs:02d}:{mins:02d}:{secs:02d}"
    return f"{mins:02d}:{secs:02d}"


class HistoryStore:
    """Manages persistent review transition history."""

    def __init__(self, path: Optional[Path | str] = None, max_records: int = MAX_HISTORY_RECORDS) -> None:
        self.path = Path(path) if path is not None else get_history_path()
        self.max_records = max(10, int(max_records))
        self.records: list[HistoryRecord] = []
        self.load()

    def load(self) -> None:
        if not self.path.exists():
            self.records = []
            return
        try:
            raw = self.path.read_text(encoding="utf-8")
            arr = json.loads(raw)
            if not isinstance(arr, list):
                self.records = []
                return
            loaded: list[HistoryRecord] = []
            for item in arr:
                if not isinstance(item, dict):
                    continue
                loaded.append(
                    HistoryRecord(
                        timestamp_iso=str(item.get("timestamp_iso", "")),
                        stage_name=str(item.get("stage_name", "")),
                        items=[str(x) for x in item.get("items", [])],
                        kind=str(item.get("kind", "approved")),
                        wait_seconds=item.get("wait_seconds"),
                        message=str(item.get("message", "")),
                    )
                )
            self.records = loaded[-self.max_records :]
        except Exception:
            self.records = []

    def append(self, record: HistoryRecord) -> None:
        self.records.insert(0, record)
        if len(self.records) > self.max_records:
            self.records = self.records[: self.max_records]
        self.save()

    def clear(self) -> None:
        self.records = []
        self.save()

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = json.dumps([asdict(r) for r in self.records], ensure_ascii=False, indent=2)
        fd, tmp_name = tempfile.mkstemp(prefix=".hist_", suffix=".tmp", dir=str(self.path.parent))
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(payload)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp_name, self.path)
        except Exception:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass
            raise

    def export_csv(self, out_path: Path | str) -> Path:
        target = Path(out_path)
        target.parent.mkdir(parents=True, exist_ok=True)
        kind_zh = {
            "approved": "审核通过",
            "rejected": "审核未通过",
            "cleared": "状态结束",
        }
        with target.open("w", encoding="utf-8-sig", newline="") as f:
            writer = csv.writer(f)
            writer.writerow(["时间", "奇域名称", "审核项", "结果", "等待耗时", "详情"])
            for r in self.records:
                writer.writerow([
                    r.timestamp_iso,
                    r.stage_name,
                    "、".join(r.items),
                    kind_zh.get(r.kind, r.kind),
                    format_duration(r.wait_seconds),
                    r.message,
                ])
        return target
