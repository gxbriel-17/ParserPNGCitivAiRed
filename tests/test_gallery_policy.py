"""Cross-runtime parity tests for Desktop gallery_policy using shared fixtures."""
from __future__ import annotations

import json
from pathlib import Path
import unittest

from core.gallery_policy import author_filter_decision, item_matches_gallery_scope


FIXTURE_PATH = Path(__file__).resolve().parent / "fixtures" / "gallery-policy.json"


class GalleryPolicyFixtureTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.fixtures = json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))

    def test_author_cases(self) -> None:
        for case in self.fixtures["author_cases"]:
            with self.subTest(case=case["name"]):
                actual = author_filter_decision(
                    case["item"],
                    case["blocked"],
                    enabled=True,
                    unknown_author_policy=case.get("unknown_author_policy", "skip"),
                )
                self.assertEqual(actual, case["expected"])

    def test_scope_cases(self) -> None:
        for case in self.fixtures["scope_cases"]:
            with self.subTest(case=case["name"]):
                target = case["target"]
                ok, reason = item_matches_gallery_scope(
                    case["item"],
                    model_id=target.get("modelId"),
                    version_id=target.get("modelVersionId"),
                    known_version_ids=target.get("knownVersionIds"),
                    expected_post_id=target.get("expectedPostId"),
                )
                self.assertEqual(ok, case["expected_ok"], msg=reason)


if __name__ == "__main__":
    unittest.main()
