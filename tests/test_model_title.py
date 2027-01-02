from __future__ import annotations

import io
import json
import unittest
from unittest.mock import patch

import civitai_gui
from core.model_title import fetch_civitai_folder_title


class ModelTitleTests(unittest.TestCase):
    def test_fetch_civitai_folder_title_resolves_model_and_version_and_is_reexported(self):
        self.assertIs(civitai_gui.fetch_civitai_folder_title, fetch_civitai_folder_title)
        payload = json.dumps({
            "name": "Base Model",
            "modelVersions": [{"id": 99, "name": "v2.0"}],
        }).encode("utf-8")

        class FakeResp(io.BytesIO):
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

        class FakeOpener:
            def open(self, req, timeout=8):
                return FakeResp(payload)

        with patch("core.model_title.urllib.request.build_opener", return_value=FakeOpener()):
            self.assertEqual(fetch_civitai_folder_title("10", None), "Base Model")
            self.assertEqual(fetch_civitai_folder_title("10", "99"), "v2.0")


if __name__ == "__main__":
    unittest.main()
