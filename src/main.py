"""Application entry point for Miliastra Review Watcher."""

from __future__ import annotations

import argparse
import ctypes
import sys
from pathlib import Path

from PyQt5.QtWidgets import QApplication

from . import APP_ID, APP_NAME, __version__
from .alerts.sound_alert import ensure_all_default_sounds
from .core.config import load_config
from .infra.logging_setup import setup_logging
from .infra.paths import get_app_dir, get_resource_dir, is_frozen
from .infra.single_instance import SingleInstanceGuard
from .infra.window_capture import enable_dpi_awareness
from .ui.main_window import MainWindow
from .ui.theme import build_app_icon


def _run_smoke_test(out_path: str | None) -> int:
    import cv2
    import numpy as np
    import psutil
    import win32gui
    from PIL import Image

    enable_dpi_awareness()
    sounds = ensure_all_default_sounds()
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)

    cfg = load_config()
    cfg.monitor.close_to_tray = False
    cfg.monitor.auto_start_monitoring = False
    cfg.hud.enabled = False
    win = MainWindow(cfg)

    ocr_ok = win.ocr_worker.ensure_started()
    ocr_lang = win.ocr_worker.language_tag
    res = win.detector.analyze_frame(np.zeros((576, 1024, 3), dtype=np.uint8), use_ocr=False)

    win.quit_app()

    all_sounds_ok = all(p.exists() for p in sounds.values())
    icon_ok = (get_resource_dir() / "assets" / "app_icon.png").exists()
    from .infra.wgc_capture import WGC_AVAILABLE

    summary = (
        f"SMOKE_OK | frozen={is_frozen()} | sounds_ok={all_sounds_ok} ({len(sounds)}) | "
        f"icon_ok={icon_ok} | wgc_ok={WGC_AVAILABLE} | ocr_ok={ocr_ok} ({ocr_lang}) | cv2={cv2.__version__} | "
        f"pil={Image.__name__} | psutil={psutil.__version__} | "
        f"win32gui={bool(win32gui)} | black_page={res.is_uploaded_page}"
    )
    target = Path(out_path) if out_path else (get_app_dir() / "smoke_test_result.txt")
    target.write_text(summary, encoding="utf-8")
    print(summary)
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--smoke-test", action="store_true")
    parser.add_argument("--smoke-test-out", default="")
    parser.add_argument("--minimized", action="store_true")
    parser.add_argument("--autostart", action="store_true")
    parser.add_argument("--replace", action="store_true")
    args, _ = parser.parse_known_args()

    setup_logging()

    if args.smoke_test:
        return _run_smoke_test(args.smoke_test_out or None)

    enable_dpi_awareness()
    ensure_all_default_sounds()

    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("MiliastraWonderland.ReviewWatcher.v2")
    except Exception:
        pass

    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setWindowIcon(build_app_icon())
    app.setQuitOnLastWindowClosed(False)

    cfg = load_config()
    if args.autostart:
        cfg.monitor.auto_start_monitoring = True

    guard = SingleInstanceGuard(f"{APP_ID}-single-instance", version=__version__)
    win_holder: list[MainWindow] = []

    if not guard.try_acquire(
        on_activate=lambda: win_holder[0].restore_from_tray() if win_holder else None,
        on_replace=lambda: win_holder[0].quit_app() if win_holder else None,
        force_replace=args.replace,
    ):
        return 0

    win = MainWindow(cfg)
    win.set_release_guard_callback(guard.release)
    win_holder.append(win)
    if not args.minimized:
        win.show()

    try:
        return app.exec_()
    finally:
        guard.release()
