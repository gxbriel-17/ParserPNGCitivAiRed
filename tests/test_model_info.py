import tempfile
import unittest
from pathlib import Path

from core.model_info import INFO_FILENAME, write_model_info


class ModelInfoTests(unittest.TestCase):
    def test_full_name_and_original_version_url_are_readable(self):
        with tempfile.TemporaryDirectory() as directory:
            url = "https://civitai.red/models/123?modelVersionId=456"
            path = write_model_info(directory, model_id="123", source_url=url,
                                    model_name="Полное название модели", version_id="456",
                                    version_name="Version 1")
            self.assertEqual(path.name, INFO_FILENAME)
            text = path.read_text(encoding="utf-8-sig")
            self.assertIn("Полное название модели", text)
            self.assertIn(url, text)
            self.assertIn("Version 1", text)

    def test_unavailable_name_preserves_existing_information(self):
        with tempfile.TemporaryDirectory() as directory:
            args = dict(model_id="123", source_url="https://civitai.com/models/123")
            path = write_model_info(directory, model_name="Original name", **args)
            write_model_info(directory, **args)
            self.assertIn("Original name", Path(path).read_text(encoding="utf-8-sig"))
