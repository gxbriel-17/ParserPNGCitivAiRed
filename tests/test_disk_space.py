from __future__ import annotations

import errno
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from core.disk_space import (
    DiskSpaceGuard,
    DiskSpacePausedError,
    classify_fs_error,
    forecast_volume_requirements,
    is_enospc,
)
from zip_downloads import create_manifest_zip


class DiskSpaceTests(unittest.TestCase):
    def test_guard_reservations_account_for_concurrent_workers(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            guard = DiskSpaceGuard(safety_reserve_bytes=100)
            with patch("core.disk_space.free_bytes", return_value=1000):
                ok1, _, _ = guard.reserve(root, 400)
                ok2, _, _ = guard.reserve(root, 400)
                ok3, _, _ = guard.reserve(root, 200)
                self.assertTrue(ok1)
                self.assertTrue(ok2)
                self.assertFalse(ok3)
                self.assertEqual(guard.reserved_bytes, 800)
                guard.release(400)
                ok4, _, _ = guard.reserve(root, 200)
                self.assertTrue(ok4)

    def test_enospc_and_permission_classification(self):
        enospc_err = OSError(errno.ENOSPC, "No space left on device")
        self.assertTrue(is_enospc(enospc_err))
        code, _ = classify_fs_error(enospc_err, "C:/downloads/1.png")
        self.assertEqual(code, "enospc")

        perm_err = PermissionError(errno.EACCES, "Permission denied")
        p_code, _ = classify_fs_error(perm_err, "C:/downloads/1.png")
        self.assertEqual(p_code, "permission_denied")

    def test_forecast_flags_insufficient_volume_space(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with patch("core.disk_space.free_bytes", return_value=1024):
                forecast = forecast_volume_requirements(root, remaining_primary=50, safety_reserve_bytes=512)
                self.assertFalse(forecast["sufficient"])
                self.assertEqual(forecast["free_bytes"], 1024)

    def test_zip_creation_aborts_cleanly_on_insufficient_space_without_clobbering_existing(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src = root / "Model_ID_Search" / "model_1"
            src.mkdir(parents=True)
            img = src / "1.png"
            img.write_bytes(b"\x89PNG\r\n\x1a\n" + b"\x00" * 32)
            db_path = root / "tracking.sqlite"
            db = sqlite3.connect(db_path)
            db.execute("CREATE TABLE tracked_images (image_key TEXT PRIMARY KEY, image_id TEXT, quality TEXT, path TEXT, target_type TEXT, target_value TEXT)")
            db.execute("INSERT INTO tracked_images VALUES ('1', '1', 'HD', ?, 'model', '1')", (str(img),))
            db.commit()
            db.close()

            existing_zip = root / "out.zip"
            existing_zip.write_bytes(b"VALID_PREVIOUS_ZIP")

            with patch("core.disk_space.free_bytes", return_value=1024):
                with self.assertRaises(DiskSpacePausedError):
                    create_manifest_zip(src, existing_zip, db_path, "model", "1", "HD")
            self.assertEqual(existing_zip.read_bytes(), b"VALID_PREVIOUS_ZIP")
            self.assertFalse(existing_zip.with_name("out.zip.partial").exists())


if __name__ == "__main__":
    unittest.main()
