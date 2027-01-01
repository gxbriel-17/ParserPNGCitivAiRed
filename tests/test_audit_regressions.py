from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from core.batch_download import batch_record_valid, image_snapshot
from core.gallery_recovery import GalleryRecoveryStore
from core.http_security import trusted_url
from core.validator import validate_image_file
from image_fixtures import PNG


class AuditRegressionTests(unittest.TestCase):
    def test_network_allowlists(self):
        self.assertTrue(trusted_url("https://civitai.com/api/v1/images", "api"))
        self.assertTrue(trusted_url("https://image.civitai.com/image.png", "cdn"))
        for url in ("http://civitai.com/api/v1/images", "https://civitai.com.evil.test/api/v1/images",
                    "https://user@civitai.com/api/v1/images", "https://civitai.com:444/api/v1/images",
                    "https://civitai.com/private"):
            self.assertFalse(trusted_url(url, "api"), url)
        self.assertFalse(trusted_url("https://civitai.com/api/v1/images", "cdn"))

    def test_truncated_image_and_batch_snapshot(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            image = folder / "1.png"
            image.write_bytes(PNG)
            snapshot = image_snapshot(folder)
            record = {"files": 1, "images": snapshot}
            self.assertTrue(batch_record_valid(folder, record))
            image.write_bytes(PNG[:16])
            self.assertFalse(validate_image_file(image)[0])
            self.assertFalse(batch_record_valid(folder, record))
            self.assertFalse(batch_record_valid(folder, {"files": 1}))

    def test_partial_metadata_does_not_erase_recovery(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = GalleryRecoveryStore(tmp)
            try:
                store.remember_images([{"id": 1, "postId": 5, "userId": 9, "modelVersionIds": [42]}], "scope")
                store.remember_images([{"id": 1, "postId": None, "userId": None, "modelVersionIds": []}], "scope")
                item = store.image(1)
                self.assertEqual((item["postId"], item["userId"], item["modelVersionIds"]), (5, 9, [42]))
                self.assertEqual(len(store.gallery_images("scope")), 1)
            finally:
                store.close()
