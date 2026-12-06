"""Tests for config schema v2 migration, clamping, atomic persistence, and HistoryStore."""

import json
import tempfile
import unittest
from pathlib import Path

from src.core.config import AppConfig, CURRENT_SCHEMA_VERSION, load_config, save_config
from src.core.history import HistoryStore, format_duration
from src.core.models import HistoryRecord


class TestHistoryAndConfig(unittest.TestCase):
    def test_config_roundtrip_clamping_and_v1_migration(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "config.json"

            # v1-like JSON without schema_version, roi, webhook, hud
            v1_data = {
                "monitor": {"poll_interval_sec": 0.1, "debounce_frames": 99},
                "sound": {"enabled": True, "volume": 200},
            }
            p.write_text(json.dumps(v1_data), encoding="utf-8")
            migrated = load_config(p)
            self.assertEqual(migrated.schema_version, CURRENT_SCHEMA_VERSION)
            self.assertEqual(migrated.monitor.poll_interval_sec, 1.0)
            self.assertEqual(migrated.monitor.debounce_frames, 5)
            self.assertEqual(migrated.sound.volume, 100)
            self.assertEqual(migrated.roi.row_height_scale, 1.0)
            self.assertFalse(migrated.webhook.enabled)

            migrated.roi.x_offset_ratio = 0.025
            migrated.webhook.provider = "bark"
            save_config(migrated, p)
            reloaded = load_config(p)
            self.assertAlmostEqual(reloaded.roi.x_offset_ratio, 0.025)
            self.assertEqual(reloaded.webhook.provider, "bark")

            # Corrupt JSON recovery
            p.write_text("{invalid json", encoding="utf-8")
            fallback = load_config(p)
            self.assertEqual(fallback.monitor.poll_interval_sec, 3.0)

    def test_history_store_persistence_cap_and_csv_export(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            hp = Path(td) / "history.json"
            store = HistoryStore(hp, max_records=10)
            for i in range(15):
                store.append(
                    HistoryRecord(
                        timestamp_iso=f"2026-12-06 19:00:{i:02d}",
                        stage_name="你画我猜",
                        items=["预览信息"],
                        kind="approved",
                        wait_seconds=65.0 + i,
                        message=f"msg {i}",
                    )
                )

            reloaded = HistoryStore(hp, max_records=10)
            self.assertEqual(len(reloaded.records), 10)
            self.assertEqual(reloaded.records[0].message, "msg 14")

            csv_path = Path(td) / "out.csv"
            reloaded.export_csv(csv_path)
            csv_text = csv_path.read_text(encoding="utf-8-sig")
            self.assertIn("奇域名称", csv_text)
            self.assertIn("你画我猜", csv_text)
            self.assertIn("01:19", csv_text)
            self.assertEqual(format_duration(3661), "01:01:01")


if __name__ == "__main__":
    unittest.main()
