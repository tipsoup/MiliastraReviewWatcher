"""Interactive ROI preview canvas with drag-and-drop image testing and snapshot export."""

from __future__ import annotations

from typing import Optional

from PyQt5.QtCore import Qt, pyqtSignal
from PyQt5.QtGui import QImage, QPixmap
from PyQt5.QtWidgets import QFileDialog, QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget


class PreviewCanvas(QFrame):
    """Displays annotated live detection thumbnail and supports drag-and-drop testing."""

    file_dropped = pyqtSignal(str)

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("Card")
        self.setAcceptDrops(True)
        self._last_qimage: Optional[QImage] = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(8)

        hdr = QHBoxLayout()
        title = QLabel("实时检测区域预览")
        title.setObjectName("CardHeader")
        self.meta_lbl = QLabel("支持拖拽截图到此测试")
        self.meta_lbl.setObjectName("CardSub")
        self.save_btn = QPushButton("保存诊断图")
        self.save_btn.setEnabled(False)
        self.save_btn.clicked.connect(self._save_snapshot)
        hdr.addWidget(title)
        hdr.addSpacing(8)
        hdr.addWidget(self.meta_lbl, 1)
        hdr.addWidget(self.save_btn)
        layout.addLayout(hdr)

        self.img_lbl = QLabel("开启监测、点击「导入截图测试」或直接拖入截图")
        self.img_lbl.setAlignment(Qt.AlignCenter)
        self.img_lbl.setMinimumHeight(200)
        self.img_lbl.setStyleSheet(
            "background-color: #0B0D16; border: 1px dashed rgba(255,255,255,0.10); "
            "border-radius: 10px; color: #7481AE;"
        )
        layout.addWidget(self.img_lbl, 1)

    def dragEnterEvent(self, event) -> None:  # type: ignore[override]
        if event.mimeData().hasUrls():
            for u in event.mimeData().urls():
                if u.isLocalFile() and u.toLocalFile().lower().endswith((".png", ".jpg", ".jpeg", ".bmp")):
                    event.acceptProposedAction()
                    return
        event.ignore()

    def dropEvent(self, event) -> None:  # type: ignore[override]
        for u in event.mimeData().urls():
            fp = u.toLocalFile()
            if fp.lower().endswith((".png", ".jpg", ".jpeg", ".bmp")):
                self.file_dropped.emit(fp)
                break

    def set_frame(self, qimg: Optional[QImage], meta: str = "") -> None:
        if qimg is None or qimg.isNull():
            return
        self._last_qimage = qimg
        self.save_btn.setEnabled(True)
        if meta:
            self.meta_lbl.setText(meta)
        pm = QPixmap.fromImage(qimg)
        self.img_lbl.setPixmap(
            pm.scaled(self.img_lbl.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation)
        )

    def resizeEvent(self, event) -> None:  # type: ignore[override]
        super().resizeEvent(event)
        if self._last_qimage is not None and not self._last_qimage.isNull():
            pm = QPixmap.fromImage(self._last_qimage)
            self.img_lbl.setPixmap(
                pm.scaled(self.img_lbl.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation)
            )

    def _save_snapshot(self) -> None:
        if self._last_qimage is None:
            return
        fp, _ = QFileDialog.getSaveFileName(
            self, "保存带识别框的诊断截图", "watcher_snapshot.png", "PNG (*.png)"
        )
        if fp:
            self._last_qimage.save(fp, "PNG")
