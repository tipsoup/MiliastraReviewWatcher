"""Static safety test ensuring ZERO input/focus-stealing/window-control APIs in src/."""

import ast
import io
import tokenize
import unittest
from pathlib import Path


SRC_DIR = Path(__file__).resolve().parent.parent / "src"

FORBIDDEN_IDENTIFIERS = {
    "SendInput",
    "mouse_event",
    "keybd_event",
    "PostMessage",
    "PostMessageW",
    "PostMessageA",
    "SendMessage",
    "SendMessageW",
    "SendMessageA",
    "SetCursorPos",
    "SetForegroundWindow",
    "ShowWindow",
    "pyautogui",
    "pynput",
    "keyboard",
}


class TestReadOnlySafety(unittest.TestCase):
    def test_no_forbidden_input_or_window_control_apis(self) -> None:
        py_files = list(SRC_DIR.rglob("*.py"))
        self.assertGreater(len(py_files), 10)

        for path in py_files:
            text = path.read_text(encoding="utf-8")
            for tok in tokenize.generate_tokens(io.StringIO(text).readline):
                if tok.type == tokenize.NAME and tok.string in FORBIDDEN_IDENTIFIERS:
                    self.fail(f"Forbidden identifier {tok.string!r} found in {path}:{tok.start[0]}")

            tree = ast.parse(text, filename=str(path))
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        self.assertNotIn(
                            alias.name.split(".")[0],
                            FORBIDDEN_IDENTIFIERS,
                            f"Forbidden import {alias.name} in {path}",
                        )
                elif isinstance(node, ast.ImportFrom):
                    mod = (node.module or "").split(".")[0]
                    self.assertNotIn(mod, FORBIDDEN_IDENTIFIERS, f"Forbidden import from {mod} in {path}")
                    for alias in node.names:
                        self.assertNotIn(alias.name, FORBIDDEN_IDENTIFIERS, f"Forbidden symbol {alias.name} in {path}")
                elif isinstance(node, ast.Name):
                    self.assertNotIn(node.id, FORBIDDEN_IDENTIFIERS, f"Forbidden name {node.id} in {path}")
                elif isinstance(node, ast.Attribute):
                    self.assertNotIn(node.attr, FORBIDDEN_IDENTIFIERS, f"Forbidden attr {node.attr} in {path}")


if __name__ == "__main__":
    unittest.main()
