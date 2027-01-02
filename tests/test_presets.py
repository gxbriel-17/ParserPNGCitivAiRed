from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from core.presets import PresetStore


class PresetStoreTests(unittest.TestCase):
    def test_create_rename_export_import_and_strip_secrets(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            store = PresetStore(root / "presets.json")
            saved = store.save_preset(
                "Anime Portrait",
                {
                    "quality": "Оригинал (HD)",
                    "orientation": "Портрет",
                    "gender": "Только девушки",
                    "workers": 6,
                    "image_limit": 500,
                    "api_key": "secret-token-must-not-save",
                    "url": "https://civitai.com/models/123",
                    "output": "C:/Downloads",
                },
            )
            self.assertNotIn("api_key", saved)
            self.assertNotIn("url", saved)
            self.assertNotIn("output", saved)
            self.assertEqual(saved["workers"], 6)

            store.rename_preset("Anime Portrait", "HD Portrait")
            self.assertEqual(store.list_names(), ["HD Portrait"])
            self.assertFalse(store.is_modified("HD Portrait", saved))
            self.assertTrue(store.is_modified("HD Portrait", {**saved, "workers": 8}))

            exported = store.export_preset("HD Portrait", root / "hd_portrait.json")
            store.delete_preset("HD Portrait")
            self.assertEqual(store.list_names(), [])

            name, imported = store.import_preset(exported)
            self.assertEqual(name, "HD Portrait")
            self.assertEqual(imported["image_limit"], 500)

    def test_import_rejects_corrupt_or_invalid_preset(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            store = PresetStore(root / "presets.json")
            bad = root / "bad.json"
            bad.write_text("{broken", encoding="utf-8")
            with self.assertRaises(json.JSONDecodeError):
                store.import_preset(bad)

            bad_schema = root / "bad_ver.json"
            bad_schema.write_text(json.dumps({"_schema_version": 99, "settings": {}}), encoding="utf-8")
            with self.assertRaises(ValueError):
                store.import_preset(bad_schema)


if __name__ == "__main__":
    unittest.main()
