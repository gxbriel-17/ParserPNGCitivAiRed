from __future__ import annotations

import unittest

from core.author_blocklist import AuthorBlocklist
from core.contracts import FilterPolicy
from core.filter_preview import evaluate_filter_preview


class FilterPreviewTests(unittest.TestCase):
    def test_preview_counts_passed_rejected_reasons_and_unknown_meta(self):
        policy = FilterPolicy(
            browsing_levels=(1, 2),
            orientation="portrait",
            gender="female_only",
            min_width=512,
            skip_prompt_blacklist=True,
        )
        blocklist = AuthorBlocklist(["bad_user"])
        candidates = [
            {"id": 1, "browsingLevel": 1, "width": 600, "height": 900, "username": "good", "meta": {"prompt": "1girl, solo"}},
            {"id": 2, "browsingLevel": 16, "width": 600, "height": 900, "username": "good", "meta": {"prompt": "1girl"}},
            {"id": 3, "browsingLevel": 1, "width": 900, "height": 600, "username": "good", "meta": {"prompt": "1girl"}},
            {"id": 4, "browsingLevel": 1, "width": 600, "height": 900, "username": "bad_user", "meta": {"prompt": "1girl"}},
            {"id": 5, "browsingLevel": 1, "width": 600, "height": 900, "username": "good", "meta": {"prompt": "1girl, futanari"}},
            {"id": 6, "browsingLevel": 1, "width": 600, "height": 900, "username": "good", "meta": {}},
        ]
        report = evaluate_filter_preview(
            candidates,
            policy=policy,
            prompt_blacklist_terms=["futanari"],
            author_blocklist=blocklist,
            max_candidates=100,
        )
        self.assertEqual(report.total_candidates, 6)
        self.assertEqual(report.passed, 2)  # items 1 and 6 (unknown meta passes when require_meta=False)
        self.assertEqual(report.rejected, 4)
        self.assertEqual(report.unknown_metadata_count, 1)
        self.assertEqual(report.reasons["rating"], 1)
        self.assertEqual(report.reasons["orientation"], 1)
        self.assertEqual(report.reasons["author_blacklist"], 1)
        self.assertEqual(report.reasons["prompt_blacklist"], 1)
        self.assertIn("эвристикой", report.disclaimer)

    def test_preview_respects_max_candidates_and_overlapping_count(self):
        policy = FilterPolicy(browsing_levels=(1,), orientation="portrait", min_width=1000)
        candidates = [
            {"id": i, "browsingLevel": 8, "width": 200, "height": 100, "username": "u"}
            for i in range(150)
        ]
        report = evaluate_filter_preview(candidates, policy=policy, max_candidates=25)
        self.assertEqual(report.total_candidates, 25)
        self.assertEqual(report.rejected, 25)
        self.assertEqual(report.overlapping_rejections, 25)
        self.assertEqual(report.most_restrictive_filter, "rating")


if __name__ == "__main__":
    unittest.main()
