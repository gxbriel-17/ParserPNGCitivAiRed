from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from core.settings_store import load_settings, load_settings_with_status, save_settings


class SettingsStoreTests(unittest.TestCase):
    def test_atomic_save_migrates_schema_and_removes_secrets(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "user" / "settings.json"
            saved = save_settings(
                path,
                {
                    "url": "https://civitai.com/models/1",
                    "workers": 5,
                    "browsing_levels": [4, 1, 4],
                    "skip_buzz": True,
                    "api_key": "must-not-be-persisted",
                    "nsfw": "Mature",
                },
            )
            self.assertEqual(saved["_schema_version"], 1)
            self.assertEqual(saved["browsing_levels"], [1, 4])
            self.assertNotIn("api_key", saved)
            self.assertNotIn("nsfw", saved)
            self.assertFalse(list(path.parent.glob("*.tmp")))
            self.assertEqual(json.loads(path.read_text(encoding="utf-8")), saved)

    def test_replaces_settings_with_a_valid_backup(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "settings.json"
            save_settings(path, {"url": "first", "output": "downloads"})
            save_settings(path, {"url": "second", "output": "downloads"})
            backup = json.loads(path.with_name("settings.json.bak").read_text(encoding="utf-8"))
            self.assertEqual(backup["url"], "first")
            self.assertEqual(json.loads(path.read_text(encoding="utf-8"))["url"], "second")

    def test_backup_does_not_retain_a_legacy_api_key(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "settings.json"
            path.write_text(json.dumps({"url": "old", "api_key": "secret"}), encoding="utf-8")
            save_settings(path, {"url": "new"})
            backup = json.loads(path.with_name("settings.json.bak").read_text(encoding="utf-8"))
            self.assertNotIn("api_key", backup)
            self.assertEqual(backup["url"], "old")

    def test_migrates_legacy_location_without_deleting_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            current, legacy = root / "appdata" / "settings.json", root / "legacy.json"
            legacy.write_text(json.dumps({"url": "old", "nsfw": "None"}), encoding="utf-8")
            migrated = load_settings(current, legacy)
            self.assertEqual(migrated["url"], "old")
            self.assertEqual(migrated["_schema_version"], 1)
            self.assertTrue(current.exists())
            self.assertTrue(legacy.exists())

    def test_invalid_settings_are_preserved_for_recovery(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "settings.json"
            path.write_text("{broken", encoding="utf-8")
            self.assertEqual(load_settings(path), {})
            self.assertEqual(path.read_text(encoding="utf-8"), "{broken")
            self.assertTrue(list(path.parent.glob("settings.json.corrupt-*")))

    def test_rejects_unknown_rating_levels_and_invalid_types(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "settings.json"
            with self.assertRaises(ValueError):
                save_settings(path, {"browsing_levels": [0]})
            with self.assertRaises(ValueError):
                save_settings(path, {"skip_buzz": "yes"})

    def test_corrupt_primary_recovers_from_valid_bak_and_preserves_corrupt(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "settings.json"
            save_settings(path, {"url": "https://civitai.com/models/10", "workers": 4})
            save_settings(path, {"url": "https://civitai.com/models/20", "workers": 6})
            # Corrupt primary; valid .bak has models/10
            path.write_text("{corrupt-json", encoding="utf-8")
            restored, warning = load_settings_with_status(path)
            self.assertEqual(restored["url"], "https://civitai.com/models/10")
            self.assertEqual(restored["workers"], 4)
            self.assertIsNotNone(warning)
            self.assertTrue(list(path.parent.glob("settings.json.corrupt-*")))
            self.assertEqual(json.loads(path.read_text(encoding="utf-8"))["url"], "https://civitai.com/models/10")

    def test_corrupt_primary_and_corrupt_bak_falls_back_to_defaults_with_warning(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "settings.json"
            save_settings(path, {"url": "first"})
            save_settings(path, {"url": "second"})
            path.write_text("{broken-primary", encoding="utf-8")
            path.with_name("settings.json.bak").write_text("{broken-bak", encoding="utf-8")
            restored, warning = load_settings_with_status(path)
            self.assertEqual(restored, {})
            self.assertIsNotNone(warning)


if __name__ == "__main__":
    unittest.main()
