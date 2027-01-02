from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from core.collection_manager import filter_and_sort_collections, scan_collections


class CollectionManagerTests(unittest.TestCase):
    def test_scan_filter_and_sort_collections(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            c1 = root / "Model_ID_Search" / "Alpha [10]"
            c1.mkdir(parents=True)
            (c1 / "model_info.txt").write_text("Title: Alpha Style\nModel ID: 10\n", encoding="utf-8")
            (c1 / "1.png").write_bytes(b"123456")

            c2 = root / "Tag_Search" / "anime [abcd1234]"
            c2.mkdir(parents=True)
            (c2 / "search_info.txt").write_text("Labels: anime\nScope ID: abcd1234\n", encoding="utf-8")
            (c2 / ".incoming").mkdir()
            (c2 / ".incoming" / "2.png.part").write_bytes(b"part")

            scanned = scan_collections(root)
            self.assertEqual(len(scanned), 2)
            by_name = {c.name: c for c in scanned}
            self.assertEqual(by_name["Alpha Style"].image_count, 1)
            self.assertEqual(by_name["Alpha Style"].status, "ready")
            self.assertEqual(by_name["anime"].status, "partial_staging")

            filtered = filter_and_sort_collections(scanned, query="Alpha", sort_by="files", descending=True)
            self.assertEqual([c.target_id for c in filtered], ["10"])

            sorted_all = filter_and_sort_collections(scanned, sort_by="files", descending=True)
            self.assertEqual([c.target_id for c in sorted_all], ["10", "abcd1234"])


if __name__ == "__main__":
    unittest.main()
