from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from core.collection_update import (
    discover_collection_targets,
    load_update_state,
    pending_update_targets,
    save_update_state,
)


class CollectionUpdateTests(unittest.TestCase):
    def test_discovers_targets_from_model_info_and_folder_names_without_urls(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            m1 = root / "Model_ID_Search" / "Hassaku [2641326]"
            m1.mkdir(parents=True)
            (m1 / "model_info.txt").write_text(
                "Title: Hassaku\nModel ID: 2641326\nURL: https://civitai.red/models/2641326/hassaku\n",
                encoding="utf-8",
            )
            (m1 / "1.png").write_bytes(b"img")

            m2 = root / "Model_ID_Search" / "model_999"
            m2.mkdir(parents=True)

            v1 = root / "Model_Version_ID_Search" / "modelVersion_777"
            v1.mkdir(parents=True)

            targets = discover_collection_targets(root)
            self.assertEqual([t.key for t in targets], ["model:2641326", "model:999", "modelVersion:777"])
            self.assertEqual(targets[0].existing_files, 1)
            self.assertEqual(targets[0].url, "https://civitai.red/models/2641326/hassaku")

    def test_update_state_tracks_completed_and_retries_only_failed_or_pending(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            m1 = root / "Model_ID_Search" / "A [1]"
            m2 = root / "Model_ID_Search" / "B [2]"
            m1.mkdir(parents=True)
            m2.mkdir(parents=True)
            targets = discover_collection_targets(root)

            state = load_update_state(root)
            state["completed"]["model:1"] = {"new_files": 3}
            state["failed"]["model:2"] = {"code": 1}
            save_update_state(root, state)

            reloaded = load_update_state(root)
            pending = pending_update_targets(targets, reloaded)
            self.assertEqual([t.key for t in pending], ["model:2"])
            failed_only = pending_update_targets(targets, reloaded, retry_failed_only=True)
            self.assertEqual([t.key for t in failed_only], ["model:2"])


if __name__ == "__main__":
    unittest.main()
