"""Regression tests for the actual vendored prompt filter code (neutral fixtures only)."""
import ast
import re
import unittest
from typing import List
from pathlib import Path
from types import SimpleNamespace

SOURCE = Path(__file__).resolve().parents[1] / "CivitAI_Image_grabber_upstream" / "civit_image_downloader.py"


def load_filter_functions():
    tree = ast.parse(SOURCE.read_text(encoding="utf-8"))
    helper = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "_prompt_contains_any_term")
    klass = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "CivitaiDownloader")
    method = next(n for n in klass.body if isinstance(n, ast.FunctionDef) and n.name == "_item_matches_filters")
    namespace = {
        "re": re,
        "Dict": dict,
        "List": List,
        "Any": object,
        "extract_image_meta": lambda item: item.get("meta") or {},
        "DEFAULT_PROMPT_BLOCKLIST": ("furry", "anthro", "kemono"),
    }
    for node in (helper, method):
        code = compile(ast.Module(body=[node], type_ignores=[]), str(SOURCE), "exec")
        exec(code, namespace)
    return namespace["_prompt_contains_any_term"], namespace["_item_matches_filters"]


class PromptFilterTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.match, cls.filter = load_filter_functions()

    def check_item(self, prompt=None, **overrides):
        args = dict(browsing_levels=None, min_width=0, min_height=0,
                    orientation="any", min_reactions=0, require_meta=False,
                    include_words=None, exclude_words=None,
                    skip_prompt_blacklist=True, gender_filter="any")
        args.update(overrides)
        fake = SimpleNamespace(args=SimpleNamespace(**args))
        if prompt is not None:
            item = {"meta": {"prompt": prompt}}
        else:
            item = {}
        return self.filter(fake, item)

    def test_missing_prompt_does_not_trigger_text_blacklist(self):
        self.assertTrue(self.check_item())
        self.assertTrue(self.check_item(""))

    def test_metadata_required_is_independent(self):
        self.assertFalse(self.check_item(require_meta=True))

    def test_blacklist_terms_match_with_boundaries(self):
        self.assertFalse(self.check_item("portrait, FURRY character"))
        self.assertFalse(self.check_item("anthro_wolf"))
        self.assertTrue(self.check_item("furryish wallpaper"))

    def test_negative_prompt_does_not_trigger_blacklist(self):
        self.assertTrue(self.check_item("portrait of a woman" + chr(10) + "Negative prompt: furry, anthro"))

    def test_custom_exclusion_matches_whole_terms(self):
        self.assertFalse(self.check_item("portrait, low_res", exclude_words="low-res"))
        self.assertTrue(self.check_item("portrait, watercolor", exclude_words="water"))

    def test_required_words_do_not_match_substrings(self):
        self.assertFalse(self.check_item("watercolor painting", skip_prompt_blacklist=False, include_words="water"))
        self.assertTrue(self.check_item("water color painting", skip_prompt_blacklist=False, include_words="water"))
        self.assertFalse(self.check_item("portrait", skip_prompt_blacklist=False, include_words="woman"))


if __name__ == "__main__":
    unittest.main()
