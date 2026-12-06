"""Read-only Windows.Graphics.Capture (WGC) backend for occlusion-piercing capture."""

from __future__ import annotations

import ctypes
import ctypes.wintypes
import threading
from typing import Any, Optional

import numpy as np
import win32gui

try:
    from windows_capture import WindowsCapture

    WGC_AVAILABLE = True
except Exception:
    WindowsCapture = None  # type: ignore[assignment,misc]
    WGC_AVAILABLE = False


DWMWA_EXTENDED_FRAME_BOUNDS = 9


def _get_window_capture_bounds(hwnd: int) -> Optional[tuple[int, int, int, int]]:
    """Return DWM extended frame bounds (fallback to GetWindowRect) in screen pixels."""
    try:
        rect = ctypes.wintypes.RECT()
        hr = ctypes.windll.dwmapi.DwmGetWindowAttribute(
            int(hwnd),
            DWMWA_EXTENDED_FRAME_BOUNDS,
            ctypes.byref(rect),
            ctypes.sizeof(rect),
        )
        if hr == 0 and rect.right > rect.left and rect.bottom > rect.top:
            return (int(rect.left), int(rect.top), int(rect.right), int(rect.bottom))
    except Exception:
        pass
    try:
        wl, wt, wr, wb = win32gui.GetWindowRect(int(hwnd))
        if wr > wl and wb > wt:
            return (int(wl), int(wt), int(wr), int(wb))
    except Exception:
        pass
    return None


def _crop_frame_to_client(
    rgb: np.ndarray,
    hwnd: int,
    client_rect: tuple[int, int, int, int],
) -> np.ndarray:
    """Crop full-window WGC frame to the exact client area when window has borders/titlebar."""
    fh, fw = rgb.shape[:2]
    cl_l, cl_t, cl_r, cl_b = client_rect
    cl_w = max(0, cl_r - cl_l)
    cl_h = max(0, cl_b - cl_t)
    if cl_w <= 0 or cl_h <= 0:
        return rgb
    if abs(fw - cl_w) <= 2 and abs(fh - cl_h) <= 2:
        return rgb

    bounds = _get_window_capture_bounds(hwnd)
    if bounds is not None:
        bl, bt, _br, _bb = bounds
        ox = max(0, cl_l - bl)
        oy = max(0, cl_t - bt)
        if ox + cl_w <= fw and oy + cl_h <= fh:
            return rgb[oy : oy + cl_h, ox : ox + cl_w]

    # Fallback: align bottom-center if frame includes titlebar/shadow
    if fh >= cl_h and fw >= cl_w:
        ox = max(0, (fw - cl_w) // 2)
        oy = max(0, fh - cl_h)
        return rgb[oy : oy + cl_h, ox : ox + cl_w]
    return rgb


class WgcCaptureManager:
    """On-demand thread-safe WGC capture stream with zero idle CPU overhead."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._hwnd: int = 0
        self._control: Any = None
        self._client_rect: tuple[int, int, int, int] = (0, 0, 0, 0)
        self._want_event = threading.Event()
        self._ready_event = threading.Event()
        self._latest_rgb: Optional[np.ndarray] = None
        self._session_closed = False

    def _stop_session_locked(self) -> None:
        ctrl = self._control
        self._control = None
        self._hwnd = 0
        self._want_event.clear()
        self._ready_event.clear()
        if ctrl is not None:
            try:
                if not ctrl.is_finished():
                    ctrl.stop()
            except Exception:
                pass

    def _ensure_session_locked(self, hwnd: int) -> bool:
        if not WGC_AVAILABLE or WindowsCapture is None:
            return False
        if (
            self._control is not None
            and self._hwnd == hwnd
            and not self._session_closed
        ):
            try:
                if not self._control.is_finished():
                    return True
            except Exception:
                pass

        self._stop_session_locked()
        self._session_closed = False
        self._hwnd = hwnd

        try:
            cap = WindowsCapture(
                cursor_capture=False,
                draw_border=False,
                window_hwnd=int(hwnd),
            )
        except Exception:
            self._hwnd = 0
            return False

        manager = self

        @cap.event
        def on_frame_arrived(frame: Any, capture_control: Any) -> None:
            if not manager._want_event.is_set():
                return
            try:
                buf = np.asarray(frame.frame_buffer, dtype=np.uint8)
                if buf.ndim == 3 and buf.shape[2] >= 3:
                    # windows_capture delivers BGRA (4ch) or BGR (3ch)
                    rgb = buf[:, :, [2, 1, 0]]
                    cropped = _crop_frame_to_client(rgb, hwnd, manager._client_rect)
                    manager._latest_rgb = np.ascontiguousarray(cropped, dtype=np.uint8)
                else:
                    manager._latest_rgb = None
            except Exception:
                manager._latest_rgb = None
            finally:
                manager._want_event.clear()
                manager._ready_event.set()

        @cap.event
        def on_closed() -> None:
            manager._session_closed = True
            manager._want_event.clear()
            manager._ready_event.set()

        try:
            self._control = cap.start_free_threaded()
            return True
        except Exception:
            self._control = None
            self._hwnd = 0
            return False

    def capture_frame(
        self,
        hwnd: int,
        client_rect: tuple[int, int, int, int],
        timeout_sec: float = 0.85,
    ) -> Optional[np.ndarray]:
        if not WGC_AVAILABLE or not hwnd:
            return None
        with self._lock:
            if not self._ensure_session_locked(hwnd):
                return None
            self._client_rect = client_rect
            self._latest_rgb = None
            self._ready_event.clear()
            self._want_event.set()

        arrived = self._ready_event.wait(timeout_sec)
        if not arrived:
            self._want_event.clear()
            return None
        with self._lock:
            if self._session_closed:
                self._stop_session_locked()
                return None
            return self._latest_rgb

    def close(self) -> None:
        with self._lock:
            self._stop_session_locked()


_MANAGER = WgcCaptureManager()


def capture_window_wgc(
    hwnd: int,
    client_rect: tuple[int, int, int, int],
    timeout_sec: float = 0.85,
) -> Optional[np.ndarray]:
    return _MANAGER.capture_frame(hwnd, client_rect, timeout_sec=timeout_sec)


def close_wgc_capture() -> None:
    _MANAGER.close()
