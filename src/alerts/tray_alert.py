"""System tray notification helper."""

from __future__ import annotations

from typing import Optional

from PyQt5.QtWidgets import QApplication, QSystemTrayIcon, QWidget


def show_tray_notification(
    tray_icon: Optional[QSystemTrayIcon],
    title: str,
    message: str,
    is_error: bool = False,
) -> None:
    if tray_icon is None:
        return
    try:
        if QSystemTrayIcon.isSystemTrayAvailable() and tray_icon.isVisible():
            icon = QSystemTrayIcon.Warning if is_error else QSystemTrayIcon.Information
            tray_icon.showMessage(title, message, icon, 8000)
    except Exception:
        pass


def flash_own_window(window: Optional[QWidget]) -> None:
    """Alert the user on our OWN application window (never on the game window)."""
    if window is None:
        return
    try:
        QApplication.alert(window, 4000)
    except Exception:
        pass
