"""Build a standalone single-file Windows .exe via PyInstaller."""

from __future__ import annotations

import ctypes
import importlib.metadata
import io
import os
import struct
import sys
from pathlib import Path

from PIL import Image, ImageDraw
from PyQt5.QtCore import QLibraryInfo

from src.alerts.sound_alert import ensure_all_default_sounds


ROOT = Path(__file__).resolve().parent
ICON_PATH = ROOT / "assets" / "app_icon.ico"
ICON_PNG_PATH = ROOT / "assets" / "app_icon.png"
SOUNDS_DIR = ROOT / "assets" / "sounds"
EXE_NAME = "千星奇域审核提示器"

EXCLUDES = [
    "matplotlib",
    "scipy",
    "pandas",
    "tkinter",
    "_tkinter",
    "IPython",
    "jupyter",
    "notebook",
    "pytest",
    "sphinx",
    "PySide6",
    "PyQt6",
    "PyQt5.QtWebEngineWidgets",
    "PyQt5.QtWebEngineCore",
    "PyQt5.QtQml",
    "PyQt5.QtQuick",
    "PyQt5.QtDesigner",
    "PyQt5.QtSql",
    "PyQt5.QtTest",
    "PyQt5.QtBluetooth",
    "PyQt5.QtNfc",
    "PyQt5.QtLocation",
    "PyQt5.QtPositioning",
    "PyQt5.QtSensors",
    "PyQt5.QtSerialPort",
    "torch",
    "tensorflow",
    "sklearn",
    "sympy",
    "bokeh",
    "dask",
    "numba",
    "llvmlite",
    "pyarrow",
    "h5py",
    "lxml",
    "sqlalchemy",
    "PIL.ImageTk",
]

HIDDEN_IMPORTS = [
    "win32gui",
    "win32ui",
    "win32process",
    "pywintypes",
    "PyQt5.QtMultimedia",
    "PyQt5.QtNetwork",
    "psutil",
    "windows_capture",
]


def generate_icon(out_path: Path) -> Path:
    """Generate a crisp multi-resolution .ico file using Pillow."""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    size = 256
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    draw.rounded_rectangle(
        [(12, 12), (size - 12, size - 12)],
        radius=52,
        fill=(31, 37, 71, 255),
        outline=(157, 232, 92, 255),
        width=12,
    )
    # 4-point star constellation emblem
    cx, cy = size // 2, size // 2
    outer, inner = 74, 24
    star = [
        (cx, cy - outer),
        (cx + inner, cy - inner),
        (cx + outer, cy),
        (cx + inner, cy + inner),
        (cx, cy + outer),
        (cx - inner, cy + inner),
        (cx - outer, cy),
        (cx - inner, cy - inner),
    ]
    draw.polygon(star, fill=(157, 232, 92, 255))

    img.save(
        out_path,
        format="ICO",
        sizes=[(16, 16), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)],
    )
    return out_path


def _encode_dib_bgra_32(im_rgba: Image.Image) -> bytes:
    """Encode an RGBA Pillow image as an uncompressed 32-bit BGRA BMP DIB for .ico."""
    w, h = im_rgba.size
    px = im_rgba.load()
    xor_buf = bytearray()
    and_stride = ((w + 31) // 32) * 4
    and_buf = bytearray(and_stride * h)

    for y in range(h - 1, -1, -1):
        row_off = (h - 1 - y) * and_stride
        for x in range(w):
            r, g, b, a = px[x, y]
            xor_buf.extend((b, g, r, a))
            if a == 0:
                and_buf[row_off + (x >> 3)] |= 1 << (7 - (x & 7))

    img_size = len(xor_buf) + len(and_buf)
    header = struct.pack(
        "<IIIHHIIIIII",
        40,        # biSize
        w,         # biWidth
        h * 2,     # biHeight (XOR + AND masks)
        1,         # biPlanes
        32,        # biBitCount
        0,         # biCompression (BI_RGB)
        img_size,  # biSizeImage
        0,
        0,
        0,
        0,
    )
    return header + bytes(xor_buf) + bytes(and_buf)


def build_windows_ico_from_png(png_path: Path, out_ico: Path) -> Path:
    """Build a Windows-standard multi-resolution .ico (BMP DIBs for 16..128, PNG for 256)."""
    out_ico.parent.mkdir(parents=True, exist_ok=True)
    with Image.open(png_path) as src:
        base = src.convert("RGBA")

    entries: list[tuple[int, int, bytes]] = []
    for sz in (16, 24, 32, 48, 64, 128):
        resized = base.resize((sz, sz), Image.Resampling.LANCZOS)
        entries.append((sz, sz, _encode_dib_bgra_32(resized)))

    resized_256 = base.resize((256, 256), Image.Resampling.LANCZOS)
    png_buf = io.BytesIO()
    resized_256.save(png_buf, format="PNG")
    entries.append((256, 256, png_buf.getvalue()))

    count = len(entries)
    icondir = struct.pack("<HHH", 0, 1, count)
    offset = 6 + 16 * count
    dir_entries = bytearray()
    payloads = bytearray()
    for w, h, data in entries:
        dir_entries.extend(
            struct.pack(
                "<BBBBHHII",
                w if w < 256 else 0,
                h if h < 256 else 0,
                0,
                0,
                1,
                32,
                len(data),
                offset,
            )
        )
        payloads.extend(data)
        offset += len(data)

    out_ico.write_bytes(icondir + bytes(dir_entries) + bytes(payloads))
    return out_ico


def main() -> int:
    sounds = ensure_all_default_sounds(SOUNDS_DIR)
    if ICON_PNG_PATH.exists():
        build_windows_ico_from_png(ICON_PNG_PATH, ICON_PATH)
    elif not ICON_PATH.exists():
        generate_icon(ICON_PATH)

    out_name = EXE_NAME
    default_exe = ROOT / "dist" / f"{EXE_NAME}.exe"
    if default_exe.exists():
        try:
            with default_exe.open("r+b"):
                pass
        except OSError:
            out_name = f"{EXE_NAME}_v2.0"
            print(f"Notice: {default_exe.name} is currently in use; building {out_name}.exe instead.")

    pyi_args = [
        "--onefile",
        "--windowed",
        "--noconfirm",
        "--name",
        out_name,
        "--icon",
        str(ICON_PATH),
    ]

    if ICON_PNG_PATH.exists():
        pyi_args.extend(["--add-data", f"{ICON_PNG_PATH}{os.pathsep}assets"])

    for spath in sounds.values():
        pyi_args.extend(["--add-data", f"{spath}{os.pathsep}assets/sounds"])

    qt_bin = Path(QLibraryInfo.location(QLibraryInfo.BinariesPath))
    if qt_bin.is_dir():
        pyi_args.extend(["--paths", str(qt_bin)])

    qt_plugins = Path(QLibraryInfo.location(QLibraryInfo.PluginsPath))
    for sub in ("platforms", "styles", "imageformats", "mediaservice", "audio"):
        sub_dir = qt_plugins / sub
        if sub_dir.is_dir():
            pyi_args.extend(["--add-data", f"{sub_dir}{os.pathsep}PyQt5/Qt5/plugins/{sub}"])

    for hi in HIDDEN_IMPORTS:
        pyi_args.extend(["--hidden-import", hi])

    for ex in EXCLUDES:
        pyi_args.extend(["--exclude-module", ex])

    pyi_args.append(str(ROOT / "app_entry.py"))

    # Bypass obsolete 'pathlib' backport metadata check when standard library pathlib is active
    orig_dist = importlib.metadata.distribution

    def _safe_dist(name: str):
        if name == "pathlib":
            raise importlib.metadata.PackageNotFoundError(name)
        return orig_dist(name)

    importlib.metadata.distribution = _safe_dist

    from PyInstaller.__main__ import run as pyi_run

    os.chdir(str(ROOT))
    pyi_run(pyi_args)

    exe_path = ROOT / "dist" / f"{out_name}.exe"
    if not exe_path.exists():
        print(f"ERROR: Expected output not found: {exe_path}")
        return 1

    try:
        ctypes.windll.shell32.SHChangeNotify(0x00002000, 0x0005, str(exe_path), None)
        ctypes.windll.shell32.SHChangeNotify(0x08000000, 0x0000, None, None)
    except Exception:
        pass

    size_mb = exe_path.stat().st_size / (1024.0 * 1024.0)
    print(f"\nBUILD SUCCESS: {exe_path} ({size_mb:.2f} MB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
