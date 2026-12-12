import tempfile
import unittest
from pathlib import Path

from core.contracts import FilterPolicy, JobSpec
from core.state import CheckpointState, JobMismatchError


class TestContracts(unittest.TestCase):
    def test_canonical_hash_is_order_independent(self):
        p1 = FilterPolicy(browsing_levels=(4, 1, 2), include_words=("Anime", "solo"), exclude_words=("blur", "lowres"))
        p2 = FilterPolicy(browsing_levels=(1, 2, 4), include_words=("solo", "anime"), exclude_words=("lowres", "blur"))
        j1 = JobSpec(source="civitai", output_dir="./downloads", model_id="4982", filter_policy=p1)
        j2 = JobSpec(source="CivitAI", output_dir="./downloads", model_id="4982", filter_policy=p2)
        self.assertEqual(j1.canonical_hash(), j2.canonical_hash())

    def test_canonical_hash_changes_on_filter_change(self):
        j1 = JobSpec(source="civitai", output_dir="./downloads", model_id="4982", filter_policy=FilterPolicy(min_width=0))
        j2 = JobSpec(source="civitai", output_dir="./downloads", model_id="4982", filter_policy=FilterPolicy(min_width=512))
        self.assertNotEqual(j1.canonical_hash(), j2.canonical_hash())

    def test_output_directory_changes_job_identity(self):
        first = JobSpec(source="civitai", output_dir="./images-a")
        second = JobSpec(source="civitai", output_dir="./images-b")
        self.assertNotEqual(first.canonical_hash(), second.canonical_hash())

    def test_equivalent_output_paths_share_identity(self):
        first = JobSpec(source="civitai", output_dir="./images/../images")
        second = JobSpec(source="civitai", output_dir="./images")
        self.assertEqual(first.canonical_hash(), second.canonical_hash())

    def test_checkpoint_rejects_different_output_directory(self):
        first = JobSpec(source="civitai", output_dir="./images-a")
        second = JobSpec(source="civitai", output_dir="./images-b")
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "checkpoint.json"
            CheckpointState.for_job(first).save(path)
            with self.assertRaises(JobMismatchError):
                CheckpointState.load(path, second)

    def test_invalid_filter_policy_raises(self):
        with self.assertRaises(ValueError):
            FilterPolicy(browsing_levels=())
        with self.assertRaises(ValueError):
            FilterPolicy(min_width=-1)

    def test_checkpoint_save_load_and_mismatch(self):
        job = JobSpec(source="civitai", output_dir="./downloads", model_id="4982")
        other_job = JobSpec(source="civitai", output_dir="./downloads", model_id="4982", image_limit=100)
        state = CheckpointState.for_job(job)
        state.next_cursor = "cursor_abc"
        state.pages_fetched = 3
        state.items_downloaded = 42

        with tempfile.TemporaryDirectory() as tmp:
            ckpt_path = Path(tmp) / "checkpoint.json"
            state.save(ckpt_path)
            loaded = CheckpointState.load(ckpt_path, job)
            self.assertEqual(loaded.next_cursor, "cursor_abc")
            self.assertEqual(loaded.pages_fetched, 3)
            self.assertEqual(loaded.items_downloaded, 42)

            with self.assertRaises(JobMismatchError):
                CheckpointState.load(ckpt_path, other_job)


if __name__ == "__main__":
    unittest.main()
