import unittest

from civitai_gui import estimate_index_remaining


class IndexEtaTests(unittest.TestCase):
    def test_resume_excludes_previous_matches(self):
        self.assertEqual(estimate_index_remaining(120, 220, 100, 20), 100)

    def test_waits_for_enough_observations(self):
        self.assertIsNone(estimate_index_remaining(105, 220, 100, 30))
        self.assertIsNone(estimate_index_remaining(120, 220, 100, 2))
        self.assertIsNone(estimate_index_remaining(100, 220, 100, 60))

    def test_completed(self):
        self.assertEqual(estimate_index_remaining(220, 220, 100, 20), 0)
