"""Persistent Windows WinRT OCR worker (multi-language) via hidden PowerShell pipe."""

from __future__ import annotations

import json
import os
import queue
import subprocess
import tempfile
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

import numpy as np
from PIL import Image

from .multilang import select_ocr_language_tag


CREATE_NO_WINDOW = 0x08000000

_PS_WORKER_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
[Console]::InputEncoding = [System.Text.UTF8Encoding]::new($false)
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)

Add-Type -AssemblyName System.Runtime.WindowsRuntime
[Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType=WindowsRuntime] | Out-Null
[Windows.Graphics.Imaging.BitmapDecoder, Windows.Foundation, ContentType=WindowsRuntime] | Out-Null
[Windows.Storage.StorageFile, Windows.Foundation, ContentType=WindowsRuntime] | Out-Null

$asTaskGeneric = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and
    $_.GetParameters().Count -eq 1 -and
    $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
})[0]

Function Await($WinRtTask, $ResultType) {
    $asTask = $asTaskGeneric.MakeGenericMethod($ResultType)
    $netTask = $asTask.Invoke($null, @($WinRtTask))
    $netTask.Wait(-1) | Out-Null
    $netTask.Result
}

$avail = @([Windows.Media.Ocr.OcrEngine]::AvailableRecognizerLanguages)
$availTags = @($avail | ForEach-Object { [string]$_.LanguageTag })
$pref = [string]$env:MW_OCR_LANG
$lang = $null

if ($pref -and $avail.Count -gt 0) {
    $lang = $avail | Where-Object { $_.LanguageTag -eq $pref } | Select-Object -First 1
    if ($null -eq $lang) {
        $lang = $avail | Where-Object { $_.LanguageTag -like "$pref*" } | Select-Object -First 1
    }
}

if ($null -eq $lang) {
    $lang = $avail | Where-Object { $_.LanguageTag -like 'zh*' } | Select-Object -First 1
}

if ($null -eq $lang) {
    $lang = $avail | Where-Object { $_.LanguageTag -like 'en*' } | Select-Object -First 1
}

if ($null -eq $lang) {
    $lang = $avail | Select-Object -First 1
}

if ($null -eq $lang) {
    [Console]::Out.WriteLine('{"ready":false,"error":"No OCR language available","available":[]}')
    [Console]::Out.Flush()
    exit 1
}

$ocr = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage($lang)
if ($null -eq $ocr) {
    [Console]::Out.WriteLine('{"ready":false,"error":"Failed to create OcrEngine","available":[]}')
    [Console]::Out.Flush()
    exit 1
}

[Console]::Out.WriteLine((@{ready=$true; lang=$lang.LanguageTag; available=$availTags} | ConvertTo-Json -Compress))
[Console]::Out.Flush()

while ($true) {
    $lineIn = [Console]::In.ReadLine()
    if ($null -eq $lineIn) { break }
    $lineIn = $lineIn.Trim()
    if ($lineIn -eq '') { continue }
    if ($lineIn -eq '__QUIT__') { break }

    try {
        $req = $lineIn | ConvertFrom-Json
        $imgPath = [string]$req.path
        $file = Await ([Windows.Storage.StorageFile]::GetFileFromPathAsync($imgPath)) ([Windows.Storage.StorageFile])
        $stream = Await ($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
        try {
            $decoder = Await ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
            $bitmap = Await ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
            $res = Await ($ocr.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])
        } finally {
            $stream.Dispose()
        }

        $outLines = @()
        foreach ($ol in $res.Lines) {
            $ws = @($ol.Words)
            if ($ws.Count -gt 0) {
                $minX = [int][Math]::Floor(($ws | ForEach-Object { $_.BoundingRect.X } | Measure-Object -Minimum).Minimum)
                $minY = [int][Math]::Floor(($ws | ForEach-Object { $_.BoundingRect.Y } | Measure-Object -Minimum).Minimum)
                $maxX = [int][Math]::Ceiling(($ws | ForEach-Object { $_.BoundingRect.X + $_.BoundingRect.Width } | Measure-Object -Maximum).Maximum)
                $maxY = [int][Math]::Ceiling(($ws | ForEach-Object { $_.BoundingRect.Y + $_.BoundingRect.Height } | Measure-Object -Maximum).Maximum)
                $outLines += @{
                    text = [string]$ol.Text
                    x = $minX
                    y = $minY
                    w = [int]($maxX - $minX)
                    h = [int]($maxY - $minY)
                }
            } else {
                $outLines += @{
                    text = [string]$ol.Text
                    x = 0; y = 0; w = 0; h = 0
                }
            }
        }
        $resp = @{ ok = $true; lines = $outLines } | ConvertTo-Json -Compress -Depth 4
        [Console]::Out.WriteLine($resp)
        [Console]::Out.Flush()
    } catch {
        $errResp = @{ ok = $false; error = $_.Exception.Message; lines = @() } | ConvertTo-Json -Compress
        [Console]::Out.WriteLine($errResp)
        [Console]::Out.Flush()
    }
}
"""


@dataclass(frozen=True)
class OcrLine:
    text: str
    x: int
    y: int
    w: int
    h: int


def preprocess_crop_for_ocr(
    crop_rgb: np.ndarray,
    min_height: int = 96,
    pad: int = 12,
) -> tuple[Image.Image, float]:
    h, w = crop_rgb.shape[:2]
    if h < min_height and h > 0:
        scale = max(2.0, min(4.0, float(min_height) / float(h)))
    else:
        scale = 2.0 if h < 140 else 1.0

    pil_img = Image.fromarray(crop_rgb)
    if scale != 1.0:
        new_w = max(1, int(round(w * scale)))
        new_h = max(1, int(round(h * scale)))
        pil_img = pil_img.resize((new_w, new_h), Image.BICUBIC)

    if pad > 0:
        border_rgb = tuple(int(v) for v in np.median(crop_rgb[0, :], axis=0))
        padded = Image.new("RGB", (pil_img.width + pad * 2, pil_img.height + pad * 2), border_rgb)
        padded.paste(pil_img, (pad, pad))
        return padded, scale
    return pil_img, scale


class WinRTOcrWorker:
    """Thread-safe persistent PowerShell WinRT OCR worker."""

    def __init__(self, timeout_sec: float = 4.0, preferred_language: str = "auto") -> None:
        self.timeout_sec = timeout_sec
        self._preferred_language = preferred_language or "auto"
        self._lock = threading.Lock()
        self._tmp_dir = tempfile.mkdtemp(prefix="mw_ocr_")
        self._script_path = Path(self._tmp_dir) / "ocr_worker.ps1"
        self._script_path.write_text(_PS_WORKER_SCRIPT, encoding="utf-8")

        self._proc: Optional[subprocess.Popen[str]] = None
        self._stdout_queue: queue.Queue[Optional[str]] = queue.Queue()
        self._reader_thread: Optional[threading.Thread] = None
        self._restart_timestamps: list[float] = []
        self._available = False
        self._language_tag = ""
        self._available_languages: list[str] = []
        self._closed = False

    @property
    def is_available(self) -> bool:
        return self._available and not self._closed

    @property
    def language_tag(self) -> str:
        return self._language_tag

    @property
    def available_languages(self) -> list[str]:
        return list(self._available_languages)

    def set_preferred_language(self, preferred_language: str) -> None:
        new_pref = (preferred_language or "auto").strip() or "auto"
        with self._lock:
            if new_pref == self._preferred_language:
                return
            self._preferred_language = new_pref
            if self._proc is not None and self._proc.poll() is None:
                self._kill_process()
                self._available = False

    def _start_process(self) -> bool:
        now = time.monotonic()
        self._restart_timestamps = [t for t in self._restart_timestamps if now - t < 60.0]
        if len(self._restart_timestamps) >= 3:
            self._available = False
            return False
        self._restart_timestamps.append(now)

        self._kill_process()
        self._stdout_queue = queue.Queue()

        try:
            env = os.environ.copy()
            env["MW_OCR_LANG"] = (
                select_ocr_language_tag(self._preferred_language, self._available_languages)
                if self._available_languages
                else self._preferred_language
            )
            self._proc = subprocess.Popen(
                [
                    "powershell",
                    "-NoProfile",
                    "-ExecutionPolicy",
                    "Bypass",
                    "-File",
                    str(self._script_path),
                ],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                text=True,
                encoding="utf-8",
                errors="replace",
                bufsize=1,
                env=env,
                creationflags=CREATE_NO_WINDOW,
            )
        except Exception:
            self._available = False
            self._proc = None
            return False

        def _reader(proc: subprocess.Popen[str], q: queue.Queue[Optional[str]]) -> None:
            try:
                assert proc.stdout is not None
                for line in proc.stdout:
                    q.put(line)
            except Exception:
                pass
            finally:
                q.put(None)

        self._reader_thread = threading.Thread(
            target=_reader, args=(self._proc, self._stdout_queue), daemon=True
        )
        self._reader_thread.start()

        try:
            ready_raw = self._stdout_queue.get(timeout=8.0)
            if not ready_raw:
                self._kill_process()
                self._available = False
                return False
            info = json.loads(ready_raw.strip())
            self._available = bool(info.get("ready", False))
            self._language_tag = str(info.get("lang", ""))
            raw_avail = info.get("available", [])
            if isinstance(raw_avail, list):
                self._available_languages = [str(x) for x in raw_avail if str(x).strip()]
            return self._available
        except Exception:
            self._kill_process()
            self._available = False
            return False

    def ensure_started(self) -> bool:
        if self._closed:
            return False
        with self._lock:
            if self._proc is not None and self._proc.poll() is None and self._available:
                return True
            return self._start_process()

    def recognize_rgb(
        self,
        crop_rgb: np.ndarray,
        min_height: int = 96,
        pad: int = 12,
    ) -> list[OcrLine]:
        if self._closed or crop_rgb.size == 0:
            return []

        with self._lock:
            if self._proc is None or self._proc.poll() is not None or not self._available:
                if not self._start_process():
                    return []

            assert self._proc is not None and self._proc.stdin is not None
            img_pil, scale = preprocess_crop_for_ocr(crop_rgb, min_height=min_height, pad=pad)
            img_path = Path(self._tmp_dir) / "crop.png"
            try:
                img_pil.save(img_path, format="PNG")
                req = json.dumps({"path": str(img_path)}, ensure_ascii=False) + "\n"
                self._proc.stdin.write(req)
                self._proc.stdin.flush()

                raw = self._stdout_queue.get(timeout=self.timeout_sec)
                if raw is None:
                    self._available = False
                    return []
                data = json.loads(raw.strip())
                if not data.get("ok"):
                    return []
                lines: list[OcrLine] = []
                for item in data.get("lines", []):
                    text = str(item.get("text", "")).strip()
                    if not text:
                        continue
                    x = max(0, int(round((int(item.get("x", 0)) - pad) / scale)))
                    y = max(0, int(round((int(item.get("y", 0)) - pad) / scale)))
                    w = max(0, int(round(int(item.get("w", 0)) / scale)))
                    h = max(0, int(round(int(item.get("h", 0)) / scale)))
                    lines.append(OcrLine(text=text, x=x, y=y, w=w, h=h))
                return lines
            except queue.Empty:
                self._kill_process()
                self._available = False
                return []
            except Exception:
                return []

    def _kill_process(self) -> None:
        proc = self._proc
        self._proc = None
        if proc is None:
            return
        try:
            if proc.poll() is None:
                if proc.stdin:
                    try:
                        proc.stdin.write("__QUIT__\n")
                        proc.stdin.flush()
                    except Exception:
                        pass
                try:
                    proc.wait(timeout=1.0)
                except Exception:
                    proc.kill()
        except Exception:
            pass
        finally:
            for stream in (proc.stdin, proc.stdout):
                if stream is not None:
                    try:
                        stream.close()
                    except Exception:
                        pass

    def close(self) -> None:
        self._closed = True
        with self._lock:
            self._kill_process()
        try:
            for item in Path(self._tmp_dir).iterdir():
                try:
                    item.unlink()
                except OSError:
                    pass
            os.rmdir(self._tmp_dir)
        except OSError:
            pass
