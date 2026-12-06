"""Review history table page with 4 KPI summary cards, search, and CSV export."""

from __future__ import annotations

from typing import Optional

from PyQt5.QtCore import Qt, pyqtSignal
from PyQt5.QtGui import QColor
from PyQt5.QtWidgets import (
    QAbstractItemView,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ...core.history import HistoryStore, format_duration


class HistoryPage(QWidget):
    clear_requested = pyqtSignal()

    def __init__(self, store: HistoryStore, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.store = store

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 14)
        root.setSpacing(12)

        # Top 4 KPI Cards
        kpi_row = QHBoxLayout()
        kpi_row.setSpacing(10)
        self.kpi_total = self._make_kpi_card(kpi_row, "累计记录", "#DCE4FF")
        self.kpi_approved = self._make_kpi_card(kpi_row, "审核通过", "#9DE85C")
        self.kpi_rejected = self._make_kpi_card(kpi_row, "审核未通过", "#FF7878")
        self.kpi_avg_wait = self._make_kpi_card(kpi_row, "平均等待耗时", "#F0CF7A")
        root.addLayout(kpi_row)

        # Toolbar
        top = QHBoxLayout()
        title = QLabel("审核状态变更明细")
        title.setObjectName("CardHeader")
        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("按奇域名称或审核项搜索…")
        self.search_edit.textChanged.connect(self.refresh)

        export_btn = QPushButton("导出 CSV")
        export_btn.clicked.connect(self._export_csv)
        clear_btn = QPushButton("清空记录")
        clear_btn.setObjectName("DangerBtn")
        clear_btn.clicked.connect(self.clear_requested.emit)

        top.addWidget(title)
        top.addSpacing(12)
        top.addWidget(self.search_edit, 1)
        top.addWidget(export_btn)
        top.addWidget(clear_btn)
        root.addLayout(top)

        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(["时间", "奇域名称", "审核项", "结果", "等待耗时"])
        self.table.setAlternatingRowColors(True)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.verticalHeader().setVisible(False)
        hdr = self.table.horizontalHeader()
        hdr.setSectionResizeMode(0, QHeaderView.ResizeToContents)
        hdr.setSectionResizeMode(1, QHeaderView.Stretch)
        hdr.setSectionResizeMode(2, QHeaderView.ResizeToContents)
        hdr.setSectionResizeMode(3, QHeaderView.ResizeToContents)
        hdr.setSectionResizeMode(4, QHeaderView.ResizeToContents)
        root.addWidget(self.table, 1)

        self.refresh()

    @staticmethod
    def _make_kpi_card(layout: QHBoxLayout, label: str, accent: str) -> QLabel:
        card = QFrame()
        card.setObjectName("KpiCard")
        v = QVBoxLayout(card)
        v.setContentsMargins(14, 10, 14, 10)
        v.setSpacing(4)
        lbl = QLabel(label)
        lbl.setStyleSheet("color: #8895C4; font-size: 11px; background: transparent;")
        val = QLabel("0")
        val.setStyleSheet(f"color: {accent}; font-size: 20px; font-weight: bold; background: transparent;")
        v.addWidget(lbl)
        v.addWidget(val)
        layout.addWidget(card, 1)
        return val

    def refresh(self) -> None:
        all_recs = self.store.records
        approved_cnt = sum(1 for r in all_recs if r.kind == "approved")
        rejected_cnt = sum(1 for r in all_recs if r.kind == "rejected")
        waits = [r.wait_seconds for r in all_recs if r.wait_seconds is not None and r.wait_seconds >= 0]
        avg_wait = (sum(waits) / len(waits)) if waits else None

        self.kpi_total.setText(str(len(all_recs)))
        self.kpi_approved.setText(str(approved_cnt))
        self.kpi_rejected.setText(str(rejected_cnt))
        self.kpi_avg_wait.setText(format_duration(avg_wait))

        q = self.search_edit.text().strip().lower()
        filtered = [
            r
            for r in all_recs
            if not q or q in r.stage_name.lower() or any(q in it.lower() for it in r.items)
        ]

        kind_meta = {
            "approved": ("审核通过", QColor("#9DE85C")),
            "rejected": ("审核未通过", QColor("#FF7878")),
            "cleared": ("状态结束", QColor("#F0CF7A")),
        }

        self.table.setRowCount(len(filtered))
        for row_idx, rec in enumerate(filtered):
            k_txt, k_col = kind_meta.get(rec.kind, (rec.kind, QColor("#DCE4FF")))
            vals = [
                rec.timestamp_iso,
                rec.stage_name or "当前奇域",
                "、".join(rec.items),
                k_txt,
                format_duration(rec.wait_seconds),
            ]
            for col_idx, val in enumerate(vals):
                item = QTableWidgetItem(val)
                if col_idx == 3:
                    item.setForeground(k_col)
                item.setTextAlignment(Qt.AlignVCenter | (Qt.AlignCenter if col_idx in (2, 3, 4) else Qt.AlignLeft))
                self.table.setItem(row_idx, col_idx, item)

    def _export_csv(self) -> None:
        fp, _ = QFileDialog.getSaveFileName(self, "导出审核历史 CSV", "review_history.csv", "CSV (*.csv)")
        if fp:
            self.store.export_csv(fp)
