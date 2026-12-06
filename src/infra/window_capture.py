"""Read-only target window discovery and occluded-safe screen capture.

Strictly read-only: never sends mouse or keyboard input, never changes focus,
and never manipulates the target window state.
"""

from __future__ import annotations

import ctypes
import ctypes.wintypes
import sys
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Optional

import numpy as np
import psutil
import win32con
import win32gui
import win32process
import win32ui
from PIL import Image, ImageGrab

from .wgc_capture import WGC_AVAILABLE, capture_window_wgc, close_wgc_capture


TARGET_PROCESS_NAMES = {"yuanshen.exe", "genshinimpact.exe"}
TARGET_TITLE_KEYWORDS = ("原神", "genshin impact", "yuanshen")
MIN_CLIENT_WIDTH = 320
MIN_CLIENT_HEIGHT = 180

WDA_NONE = 0x00000000
WDA_EXCLUDEFROMCAPTURE = 0x00000011
DWMWA_CLOAKED = 14


class CaptureStatus(str, Enum):
    OK = "ok"
    NOT_FOUND = "not_found"
    MINIMIZED = "minimized"
    BLACK_OR_OCCLUDED = "black_or_occluded"
    ERROR = "error"


@dataclass(frozen=True)
class WindowInfo:
    hwnd: int
    title: str
    class_name: str
    process_name: str
    client_rect: tuple[int, int, int, int]
    is_minimized: bool
    is_foreground: bool
    is_cloaked: bool = False

    @property
    def width(self) -> int:
        return max(0, self.client_rect[2] - self.client_rect[0])

    @property
    def height(self) -> int:
        return max(0, self.client_rect[3] - self.client_rect[1])

    def display_label(self) -> str:
        tags: list[str] = []
        if self.is_minimized:
            tags.append("最小化")
        elif self.is_cloaked:
            tags.append("其他虚拟桌面")
        state = f" [{' / '.join(tags)}]" if tags else ""
        return f"{self.title or self.process_name} ({self.process_name}, {self.width}x{self.height}){state}"


@dataclass
class CaptureResult:
    status: CaptureStatus
    image_rgb: Optional[np.ndarray] = None
    client_rect: Optional[tuple[int, int, int, int]] = None
    method: str = ""
    is_occluded: bool = False
    is_cloaked: bool = False
    needs_elevation: bool = False
    message: str = ""


def enable_dpi_awareness() -> None:
    """Enable per-monitor DPI awareness so client coordinates match physical pixels."""
    try:
        ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
        return
    except Exception:
        pass
    try:
        ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass


def set_window_exclude_from_capture(win_id: int, exclude: bool) -> bool:
    """Exclude our OWN Qt window from desktop screen capture (Windows 10 2004+/11)."""
    if not win_id:
        return False
    try:
        affinity = WDA_EXCLUDEFROMCAPTURE if exclude else WDA_NONE
        return bool(ctypes.windll.user32.SetWindowDisplayAffinity(int(win_id), affinity))
    except Exception:
        return False


def is_current_process_admin() -> bool:
    """Return True if the current process is running with Administrator privileges."""
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def is_window_process_elevated(hwnd: int) -> bool:
    """Read-only check whether the process owning `hwnd` runs elevated (Admin)."""
    if not hwnd:
        return False
    PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
    TOKEN_QUERY = 0x0008
    TokenElevation = 20
    ERROR_ACCESS_DENIED = 5
    h_proc = None
    h_tok = None
    try:
        _, pid = win32process.GetWindowThreadProcessId(int(hwnd))
        if not pid:
            return False
        h_proc = ctypes.windll.kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, int(pid))
        if not h_proc:
            err = ctypes.GetLastError()
            return (err == ERROR_ACCESS_DENIED) and (not is_current_process_admin())
        h_tok_val = ctypes.wintypes.HANDLE()
        if not ctypes.windll.advapi32.OpenProcessToken(h_proc, TOKEN_QUERY, ctypes.byref(h_tok_val)):
            return not is_current_process_admin()
        h_tok = h_tok_val
        elevated = ctypes.wintypes.DWORD(0)
        ret_len = ctypes.wintypes.DWORD(0)
        ok = ctypes.windll.advapi32.GetTokenInformation(
            h_tok,
            TokenElevation,
            ctypes.byref(elevated),
            ctypes.sizeof(elevated),
            ctypes.byref(ret_len),
        )
        if not ok:
            return False
        return bool(elevated.value)
    except Exception:
        return False
    finally:
        if h_tok is not None:
            try:
                ctypes.windll.kernel32.CloseHandle(h_tok)
            except Exception:
                pass
        if h_proc is not None:
            try:
                ctypes.windll.kernel32.CloseHandle(h_proc)
            except Exception:
                pass


def relaunch_self_as_admin() -> bool:
    """Relaunch OUR OWN process with UAC elevation ('runas') so WGC can bypass UIPI."""
    try:
        if getattr(sys, "frozen", False):
            exe = sys.executable
            params = "--replace"
        else:
            exe = sys.executable
            params = "-m src.main --replace"
        ret = ctypes.windll.shell32.ShellExecuteW(None, "runas", exe, params, None, 1)
        return int(ret) > 32
    except Exception:
        return False


def is_window_cloaked(hwnd: int) -> bool:
    """Return True if DWM cloaks the window (e.g. located on another Virtual Desktop)."""
    if not hwnd:
        return False
    try:
        cloaked = ctypes.c_int(0)
        hr = ctypes.windll.dwmapi.DwmGetWindowAttribute(
            int(hwnd),
            DWMWA_CLOAKED,
            ctypes.byref(cloaked),
            ctypes.sizeof(cloaked),
        )
        return hr == 0 and cloaked.value != 0
    except Exception:
        return False


def _get_client_screen_rect(hwnd: int) -> tuple[int, int, int, int]:
    left, top, right, bottom = win32gui.GetClientRect(hwnd)
    sx0, sy0 = win32gui.ClientToScreen(hwnd, (left, top))
    sx1, sy1 = win32gui.ClientToScreen(hwnd, (right, bottom))
    return (sx0, sy0, sx1, sy1)


def _is_window_occluded(hwnd: int, client_rect: tuple[int, int, int, int]) -> bool:
    """Read-only Z-order check to detect if another visible window overlaps target's right panel."""
    cl_l, cl_t, cl_r, cl_b = client_rect
    w = cl_r - cl_l
    h = cl_b - cl_t
    # Right panel region of interest
    rx0, ry0, rx1, ry1 = int(cl_l + 0.72 * w), int(cl_t + 0.15 * h), int(cl_l + 0.98 * w), int(cl_t + 0.85 * h)
    try:
        cur = win32gui.GetWindow(hwnd, win32con.GW_HWNDPREV)
        steps = 0
        while cur and steps < 40:
            steps += 1
            if win32gui.IsWindowVisible(cur) and not win32gui.IsIconic(cur) and not is_window_cloaked(cur):
                ol, ot, or_, ob = win32gui.GetWindowRect(cur)
                if or_ > rx0 and ol < rx1 and ob > ry0 and ot < ry1:
                    return True
            cur = win32gui.GetWindow(cur, win32con.GW_HWNDPREV)
    except Exception:
        pass
    return False


def find_genshin_windows() -> list[WindowInfo]:
    """Enumerate visible top-level windows matching Genshin Impact (read-only)."""
    fg_hwnd = 0
    try:
        fg_hwnd = win32gui.GetForegroundWindow()
    except Exception:
        pass

    results: list[WindowInfo] = []

    def _enum_cb(hwnd: int, _extra: object) -> bool:
        try:
            cloaked = is_window_cloaked(hwnd)
            if not win32gui.IsWindowVisible(hwnd) and not cloaked:
                return True
            title = win32gui.GetWindowText(hwnd) or ""
            class_name = win32gui.GetClassName(hwnd) or ""
            _, pid = win32process.GetWindowThreadProcessId(hwnd)
            proc_name = ""
            if pid:
                try:
                    proc_name = psutil.Process(pid).name()
                except Exception:
                    proc_name = ""

            proc_lower = proc_name.lower()
            title_lower = title.lower()
            is_target_proc = proc_lower in TARGET_PROCESS_NAMES
            is_unity_title = (class_name == "UnityWndClass") and any(
                k in title_lower for k in TARGET_TITLE_KEYWORDS
            )
            is_exact_title = title.strip() in {"原神", "Genshin Impact"}

            if not (is_target_proc or is_unity_title or is_exact_title):
                return True
            if cloaked and not win32gui.IsWindowVisible(hwnd) and not (is_target_proc and class_name == "UnityWndClass"):
                return True

            is_min = bool(win32gui.IsIconic(hwnd))
            rect = (0, 0, 0, 0) if is_min else _get_client_screen_rect(hwnd)
            results.append(
                WindowInfo(
                    hwnd=hwnd,
                    title=title,
                    class_name=class_name,
                    process_name=proc_name or "unknown",
                    client_rect=rect,
                    is_minimized=is_min,
                    is_foreground=(hwnd == fg_hwnd),
                    is_cloaked=cloaked,
                )
            )
        except Exception:
            pass
        return True

    win32gui.EnumWindows(_enum_cb, None)
    results.sort(
        key=lambda w: (
            0 if not w.is_minimized else 1,
            0 if w.process_name.lower() in TARGET_PROCESS_NAMES else 1,
            -(w.width * w.height),
        )
    )
    return results


def _is_black_frame(img: np.ndarray) -> bool:
    if img.size == 0:
        return True
    return float(img.mean()) < 2.0 and float(img.std()) < 1.5


def _print_window_raw(hwnd: int, width: int, height: int, flags: int) -> Optional[np.ndarray]:
    hwnd_dc = None
    mfc_dc = None
    save_dc = None
    bitmap = None
    try:
        hwnd_dc = win32gui.GetWindowDC(hwnd)
        if not hwnd_dc:
            return None
        mfc_dc = win32ui.CreateDCFromHandle(hwnd_dc)
        save_dc = mfc_dc.CreateCompatibleDC()
        bitmap = win32ui.CreateBitmap()
        bitmap.CreateCompatibleBitmap(mfc_dc, width, height)
        save_dc.SelectObject(bitmap)

        ok = ctypes.windll.user32.PrintWindow(hwnd, save_dc.GetSafeHdc(), flags)
        if not ok:
            return None

        bmp_info = bitmap.GetInfo()
        bmp_bits = bitmap.GetBitmapBits(True)
        arr = np.frombuffer(bmp_bits, dtype=np.uint8)
        arr = arr.reshape((bmp_info["bmHeight"], bmp_info["bmWidth"], 4))
        return arr[:, :, [2, 1, 0]].copy()
    except Exception:
        return None
    finally:
        if bitmap is not None:
            try:
                win32gui.DeleteObject(bitmap.GetHandle())
            except Exception:
                pass
        if save_dc is not None:
            try:
                save_dc.DeleteDC()
            except Exception:
                pass
        if mfc_dc is not None:
            try:
                mfc_dc.DeleteDC()
            except Exception:
                pass
        if hwnd_dc is not None:
            try:
                win32gui.ReleaseDC(hwnd, hwnd_dc)
            except Exception:
                pass


def _capture_via_print_window_client(
    hwnd: int,
    client_rect: tuple[int, int, int, int],
) -> Optional[np.ndarray]:
    """Capture client area via PrintWindow, ignoring any windows stacked on top."""
    cl_l, cl_t, cl_r, cl_b = client_rect
    cl_w = cl_r - cl_l
    cl_h = cl_b - cl_t
    if cl_w <= 0 or cl_h <= 0:
        return None

    # 1. PW_CLIENTONLY (1) | PW_RENDERFULLCONTENT (2) = 3
    rgb_client = _print_window_raw(hwnd, cl_w, cl_h, 3)
    if rgb_client is not None and not _is_black_frame(rgb_client):
        return rgb_client

    # 2. PW_RENDERFULLCONTENT (2) on full window rect, then crop to client area
    try:
        wl, wt, wr, wb = win32gui.GetWindowRect(hwnd)
        win_w = wr - wl
        win_h = wb - wt
        if win_w > 0 and win_h > 0:
            rgb_win = _print_window_raw(hwnd, win_w, win_h, 2)
            if rgb_win is not None and not _is_black_frame(rgb_win):
                ox = max(0, min(win_w - 1, cl_l - wl))
                oy = max(0, min(win_h - 1, cl_t - wt))
                cropped = rgb_win[oy : oy + cl_h, ox : ox + cl_w]
                if cropped.shape[0] > 100 and cropped.shape[1] > 100 and not _is_black_frame(cropped):
                    return cropped.copy()
    except Exception:
        pass
    return None


def capture_window_client(hwnd: int, mode: str = "auto") -> CaptureResult:
    """Capture the client area of the given window handle without touching input or focus."""
    if not hwnd or not win32gui.IsWindow(hwnd):
        return CaptureResult(status=CaptureStatus.NOT_FOUND, message="未找到目标窗口")

    if win32gui.IsIconic(hwnd):
        return CaptureResult(
            status=CaptureStatus.MINIMIZED,
            message="游戏窗口已最小化，请保持窗口展开（可使用无边框窗口或普通窗口）",
        )

    try:
        client_rect = _get_client_screen_rect(hwnd)
    except Exception as exc:
        return CaptureResult(status=CaptureStatus.ERROR, message=f"获取窗口区域失败: {exc}")

    left, top, right, bottom = client_rect
    width = right - left
    height = bottom - top
    if width < MIN_CLIENT_WIDTH or height < MIN_CLIENT_HEIGHT:
        return CaptureResult(
            status=CaptureStatus.MINIMIZED,
            client_rect=client_rect,
            message=f"窗口尺寸过小 ({width}x{height})，可能处于最小化状态",
        )

    cloaked = is_window_cloaked(hwnd)
    occluded = False if cloaked else _is_window_occluded(hwnd, client_rect)
    elev_mismatch = (not is_current_process_admin()) and is_window_process_elevated(hwnd)

    # 1. Modern WGC capture first (pierces Edge/Chrome/etc. on same desktop when privileges match)
    if mode in ("auto", "wgc") and WGC_AVAILABLE and not cloaked:
        wgc_rgb = capture_window_wgc(hwnd, client_rect)
        if wgc_rgb is not None and not _is_black_frame(wgc_rgb):
            return CaptureResult(
                status=CaptureStatus.OK,
                image_rgb=wgc_rgb,
                client_rect=client_rect,
                method="WGC 穿透直采",
                is_occluded=occluded,
                is_cloaked=cloaked,
                needs_elevation=False,
            )

    # 2. Window-isolated PrintWindow fallback
    if mode in ("auto", "window_isolated"):
        pw_rgb = _capture_via_print_window_client(hwnd, client_rect)
        if pw_rgb is not None and not _is_black_frame(pw_rgb):
            return CaptureResult(
                status=CaptureStatus.OK,
                image_rgb=pw_rgb,
                client_rect=client_rect,
                method="虚拟桌面直采" if cloaked else "窗口直采 (无视遮挡)",
                is_occluded=occluded,
                is_cloaked=cloaked,
                needs_elevation=False,
            )

    if cloaked:
        return CaptureResult(
            status=CaptureStatus.BLACK_OR_OCCLUDED,
            client_rect=client_rect,
            is_occluded=False,
            is_cloaked=True,
            needs_elevation=elev_mismatch,
            message="《原神》位于非活动虚拟桌面，Windows 已暂停其后台画面合成：请切回同桌面用其他窗口直接盖住它，或在 Win+Tab 中右键《原神》勾选「在所有桌面上显示此窗口」后压在底层",
        )

    if mode == "wgc":
        return CaptureResult(
            status=CaptureStatus.BLACK_OR_OCCLUDED,
            client_rect=client_rect,
            is_occluded=occluded,
            needs_elevation=elev_mismatch,
            message=(
                "WGC 穿透直采被系统权限隔离（UIPI）拦截：请点击「以管理员权限重启」后再监测"
                if elev_mismatch
                else "WGC 穿透直采未能获取有效画面"
            ),
        )

    # 3. Screen ImageGrab fallback (only when on current active desktop)
    if mode in ("auto", "screen"):
        try:
            pil_img = ImageGrab.grab(bbox=client_rect, all_screens=True)
            rgb = np.array(pil_img.convert("RGB"), dtype=np.uint8)
            if not _is_black_frame(rgb):
                return CaptureResult(
                    status=CaptureStatus.OK,
                    image_rgb=rgb,
                    client_rect=client_rect,
                    method="屏幕捕获",
                    is_occluded=occluded,
                    needs_elevation=elev_mismatch,
                )
        except Exception:
            pass

    return CaptureResult(
        status=CaptureStatus.BLACK_OR_OCCLUDED,
        client_rect=client_rect,
        is_occluded=occluded,
        needs_elevation=elev_mismatch,
        message="捕获到纯黑画面：若游戏处于旧版独占全屏且驱动拦截直采，请切换为「无边框窗口」或现代全屏模式",
    )


def capture_from_file(path: Path | str) -> CaptureResult:
    """Load an image file as a CaptureResult for offline testing / simulation."""
    p = Path(path)
    if not p.exists():
        return CaptureResult(status=CaptureStatus.ERROR, message=f"文件不存在: {p}")
    try:
        with Image.open(p) as im:
            rgb = np.array(im.convert("RGB"), dtype=np.uint8)
        h, w = rgb.shape[:2]
        return CaptureResult(
            status=CaptureStatus.OK,
            image_rgb=rgb,
            client_rect=(0, 0, w, h),
            method="离线文件",
        )
    except Exception as exc:
        return CaptureResult(status=CaptureStatus.ERROR, message=f"读取图像失败: {exc}")
