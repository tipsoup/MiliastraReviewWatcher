"""Diagnostic log viewer page with level filter, copy, export, and clear."""

from __future__ import annotations

import datetime
from pathlib import Path
from typing import Optional

from PyQt5.QtWidgets import (
    QApplication,
    QComboBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)


class LogPage(QWidget):
    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._entries: list[tuple[str, str, str]] = []

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 14)
        root.setSpacing(10)

        card = QFrame()
        card.setObjectName("Card")
        cv = QVBoxLayout(card)
        cv.setContentsMargins(14, 12, 14, 12)
        cv.setSpacing(10)

        top = QHBoxLayout()
        title = QLabel("运行诊断日志")
        title.setObjectName("CardHeader")

        self.filter_combo = QComboBox()
        self.filter_combo.addItem("全部级别", "ALL")
        self.filter_combo.addItem("仅提醒事件", "ALERT")
        self.filter_combo.addItem("警告与错误", "WARN_ERR")
        self.filter_combo.currentIndexChanged.connect(self._render)

        copy_btn = QPushButton("复制全部")
        copy_btn.clicked.connect(self._copy_all)
        export_btn = QPushButton("导出 .log")
        export_btn.clicked.connect(self._export_log)
        clear_btn = QPushButton("清空日志")
        clear_btn.clicked.connect(self.clear)

        top.addWidget(title)
        top.addStretch(1)
        top.addWidget(self.filter_combo)
        top.addWidget(copy_btn)
        top.addWidget(export_btn)
        top.addWidget(clear_btn)
        cv.addLayout(top)

        self.view = QPlainTextEdit()
        self.view.setReadOnly(True)
        cv.addWidget(self.view, 1)
        root.addWidget(card, 1)

    def append_log(self, level: str, message: str) -> None:
        ts = datetime.datetime.now().strftime("%H:%M:%S")
        self._entries.append((ts, level, message))
        if len(self._entries) > 1500:
            self._entries = self._entries[-1200:]
        if self._matches_filter(level, message):
            self.view.appendPlainText(f"[{ts}] [{level}] {message}")

    def _matches_filter(self, level: str, message: str) -> bool:
        mode = self.filter_combo.currentData()
        if mode == "ALERT":
            return "触发提醒" in message or level == "ALERT"
        if mode == "WARN_ERR":
            return level in {"WARNING", "ERROR"}
        return True

    def _render(self) -> None:
        self.view.clear()
        lines = [
            f"[{ts}] [{lvl}] {msg}"
            for ts, lvl, msg in self._entries
            if self._matches_filter(lvl, msg)
        ]
        if lines:
            self.view.setPlainText("\n".join(lines))

    def _copy_all(self) -> None:
        cb = QApplication.clipboard()
        if cb is not None:
            cb.setText(self.view.toPlainText())

    def _export_log(self) -> None:
        fp, _ = QFileDialog.getSaveFileName(self, "导出运行日志", "watcher.log", "Log (*.log *.txt)")
        if fp:
            Path(fp).write_text(self.view.toPlainText(), encoding="utf-8")

    def clear(self) -> None:
        self._entries.clear()
        self.view.clear()
