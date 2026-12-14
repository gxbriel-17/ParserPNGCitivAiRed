import json
import tempfile
import unittest
from pathlib import Path

from core.blocklist import BlocklistConfig


class TestBlocklistConfig(unittest.TestCase):
    def test_from_flat_list_and_toggle_category(self):
        cfg = BlocklistConfig.from_flat_list(["furry", "anthro", "1boy", "futa", "buzz", "gore"])
        self.assertGreaterEqual(len(cfg.categories), 5)
        self.assertIn("furry", cfg.active_words())

        for c in cfg.categories:
            if c.name == "Furry":
                c.enabled = False
        active = cfg.active_words()
        self.assertNotIn("furry", active)
        self.assertIn("1boy", active)

    def test_add_remove_search_and_sync(self):
        cfg = BlocklistConfig.from_flat_list(["furry"])
        cfg.add_category("Custom")
        self.assertTrue(cfg.add_word("Custom", "test_tag"))
        self.assertFalse(cfg.add_word("Custom", "test_tag"))
        self.assertEqual(cfg.search("test")["Custom"], ["test_tag"])
        self.assertTrue(cfg.remove_word("Custom", "test_tag"))

        with tempfile.TemporaryDirectory() as tmp:
            cat_path = Path(tmp) / "cats.json"
            flat_path = Path(tmp) / "flat.json"
            cfg.save(cat_path)
            cfg.sync_flat_blocklist(flat_path)
            loaded = BlocklistConfig.load(cat_path)
            self.assertEqual(loaded.active_words(), ["furry"])
            self.assertEqual(json.loads(flat_path.read_text(encoding="utf-8")), ["furry"])


if __name__ == "__main__":
    unittest.main()
