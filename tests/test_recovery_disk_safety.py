import errno
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from core.batch_download import load_manifest, save_manifest
from core.disk_budget import DiskBudget, DiskSpaceError, is_disk_full
from core.durable_json import write_json
from core.settings_store import load_settings, save_settings


class RecoveryDiskSafetyTests(unittest.TestCase):
    def test_settings_backup_restored_without_secrets_or_losing_original(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "settings.json"
            save_settings(path, {"url": "first", "api_key": "secret"})
            save_settings(path, {"url": "second"})
            path.write_text("{broken", encoding="utf-8")
            warnings = []
            restored = load_settings(path, warnings=warnings)
            self.assertEqual(restored["url"], "first")
            self.assertNotIn("api_key", restored)
            self.assertTrue(warnings)
            self.assertEqual(next(path.parent.glob("settings.json.corrupt-*")).read_text(), "{broken")
            self.assertEqual(json.loads(path.read_text())["url"], "first")

    def test_manifest_backup_and_invalid_copies_are_not_marked_complete(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            data = {"version": 1, "completed": {}, "in_progress": {"hash": {"primary": 3}}}
            save_manifest(root, data)
            save_manifest(root, {**data, "in_progress": {"hash": {"primary": 4}}})
            path = root / ".civitai-batch.json"
            path.write_text("{broken", encoding="utf-8")
            warnings = []
            self.assertEqual(load_manifest(root, warnings=warnings), data)
            self.assertTrue(warnings)
            path.write_text("{broken again", encoding="utf-8")
            path.with_name(path.name + ".bak").write_text("{also broken", encoding="utf-8")
            with self.assertRaises(ValueError):
                load_manifest(root)
            self.assertEqual(path.read_text(), "{broken again")

    def test_failed_atomic_write_preserves_primary(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "state.json"
            write_json(path, {"old": True})
            with patch("core.durable_json.os.replace", side_effect=OSError(errno.ENOSPC, "full")):
                with self.assertRaises(OSError):
                    write_json(path, {"new": True})
            self.assertEqual(json.loads(path.read_text()), {"old": True})
            self.assertEqual(list(path.parent.glob("*.tmp")), [])

    def test_parallel_reservations_and_release(self):
        with tempfile.TemporaryDirectory() as tmp:
            budget = DiskBudget(reserve=10)
            folder = Path(tmp)
            with patch("core.disk_budget.shutil.disk_usage", return_value=type("Usage", (), {"free": 100})()):
                with budget.allocation(folder, 60):
                    with self.assertRaises(DiskSpaceError):
                        with budget.allocation(folder, 40):
                            pass
                with budget.allocation(folder, 80):
                    pass
                with self.assertRaises(DiskSpaceError):
                    budget.check_write(folder, 91)
            self.assertTrue(is_disk_full(OSError(errno.ENOSPC, "full")))


if __name__ == "__main__":
    unittest.main()
