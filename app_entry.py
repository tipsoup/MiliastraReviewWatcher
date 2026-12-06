"""PyInstaller top-level entry point for standalone single-file executable."""

from __future__ import annotations

import ctypes
import traceback

from src.infra.paths import get_app_dir
from src.main import main


def _show_fatal_error(exc: BaseException) -> None:
    tb = traceback.format_exc()
    try:
        log_path = get_app_dir() / "crash_error.log"
        log_path.write_text(tb, encoding="utf-8")
    except Exception:
        pass
    try:
        msg = f"程序启动或运行发生异常：\n{exc}\n\n详细信息已写入 crash_error.log"
        ctypes.windll.user32.MessageBoxW(0, msg, "千星奇域审核提示器 - 错误", 0x10)
    except Exception:
        pass


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except SystemExit:
        raise
    except Exception as exc:
        _show_fatal_error(exc)
        raise SystemExit(1)
