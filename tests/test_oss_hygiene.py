"""Open-source privacy & repository hygiene audit."""

import re
import subprocess
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent
TEXT_EXTENSIONS = {".py", ".md", ".bat", ".toml", ".txt"}

RE_USER_PATH = re.compile(r"[A-Za-z]:\\Users\\[^\\]+", re.IGNORECASE)
RE_ENV_PATH = re.compile(r"[A-Za-z]:\\Anaconda", re.IGNORECASE)
RE_UID = re.compile(r"\bUID[:：\s]*\d{8,10}\b", re.IGNORECASE)


class TestOssHygiene(unittest.TestCase):
    def test_no_personal_paths_uids_or_binary_screenshots_in_repo(self) -> None:
        # 1. No binary screenshots inside tests/
        tests_dir = ROOT / "tests"
        for ext in ("*.png", "*.jpg", "*.jpeg", "*.bmp", "*.gif"):
            found = list(tests_dir.rglob(ext))
            self.assertEqual(found, [], f"Binary fixture left in tests/: {found}")

        # 2. Scan source, tests, and docs for machine-specific paths or UIDs
        scan_roots = [
            ROOT / "src",
            ROOT / "tests",
            ROOT / "README.md",
            ROOT / "CONTRIBUTING.md",
            ROOT / "pyproject.toml",
            ROOT / "build_exe.py",
            ROOT / "app_entry.py",
            ROOT / "启动奇域审核提示器.bat",
        ]
        files: list[Path] = []
        for item in scan_roots:
            if item.is_file():
                files.append(item)
            elif item.is_dir():
                for p in item.rglob("*"):
                    if p.is_file() and p.suffix.lower() in TEXT_EXTENSIONS and "__pycache__" not in p.parts:
                        files.append(p)

        for p in files:
            content = p.read_text(encoding="utf-8", errors="ignore")
            self.assertIsNone(RE_USER_PATH.search(content), f"User path leaked in {p}")
            self.assertIsNone(RE_ENV_PATH.search(content), f"Env path leaked in {p}")
            self.assertIsNone(RE_UID.search(content), f"UID leaked in {p}")

    def test_local_private_dir_is_gitignored(self) -> None:
        if not (ROOT / ".git").exists():
            self.skipTest("Not a git repository")
        out = subprocess.check_output(
            ["git", "-C", str(ROOT), "ls-files", ".local"],
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        self.assertEqual(out.strip(), "", ".local/ must never be tracked by git")


if __name__ == "__main__":
    unittest.main()
