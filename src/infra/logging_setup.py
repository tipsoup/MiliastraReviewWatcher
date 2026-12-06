"""Structured rotating file logging + in-memory ring buffer."""

from __future__ import annotations

import logging
from collections import deque
from dataclasses import dataclass
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Callable, Optional

from .paths import get_log_dir


@dataclass(frozen=True)
class LogEntry:
    timestamp: str
    level: str
    message: str


class RingBufferHandler(logging.Handler):
    """Keeps recent log records in memory and optionally notifies a listener."""

    def __init__(self, maxlen: int = 1000) -> None:
        super().__init__()
        self.records: deque[LogEntry] = deque(maxlen=maxlen)
        self._listener: Optional[Callable[[LogEntry], None]] = None

    def set_listener(self, fn: Optional[Callable[[LogEntry], None]]) -> None:
        self._listener = fn

    def emit(self, record: logging.LogRecord) -> None:
        try:
            ts = self.formatTime(record, "%H:%M:%S")
            entry = LogEntry(timestamp=ts, level=record.levelname, message=record.getMessage())
            self.records.append(entry)
            if self._listener is not None:
                self._listener(entry)
        except Exception:
            pass


_ring_handler: Optional[RingBufferHandler] = None


def setup_logging(log_dir: Optional[Path] = None) -> RingBufferHandler:
    """Configure application logger with rotating file output and ring buffer."""
    global _ring_handler
    logger = logging.getLogger("miliastra_watcher")
    logger.setLevel(logging.INFO)

    if _ring_handler is not None:
        return _ring_handler

    ring = RingBufferHandler(maxlen=1200)
    ring.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(message)s"))
    logger.addHandler(ring)

    try:
        target_dir = log_dir if log_dir is not None else get_log_dir()
        target_dir.mkdir(parents=True, exist_ok=True)
        fh = RotatingFileHandler(
            target_dir / "watcher.log",
            maxBytes=2 * 1024 * 1024,
            backupCount=3,
            encoding="utf-8",
        )
        fh.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(message)s"))
        logger.addHandler(fh)
    except Exception:
        pass

    _ring_handler = ring
    return ring


def get_logger() -> logging.Logger:
    return logging.getLogger("miliastra_watcher")
