from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass
from pathlib import Path

from core.contracts import JobSpec


class JobMismatchError(ValueError):
    """Raised when a checkpoint's canonical hash does not match the current JobSpec."""


@dataclass
class CheckpointState:
    """Serializable checkpoint for resumable download jobs."""

    job_hash: str
    schema_version: str
    next_cursor: str | None = None
    pages_fetched: int = 0
    items_seen: int = 0
    items_downloaded: int = 0
    items_skipped: int = 0
    status: str = "running"

    @classmethod
    def for_job(cls, job: JobSpec) -> CheckpointState:
        return cls(
            job_hash=job.canonical_hash(),
            schema_version=job.schema_version,
        )

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = path.with_suffix(path.suffix + ".tmp")
        tmp_path.write_text(
            json.dumps(asdict(self), indent=2, sort_keys=True),
            encoding="utf-8",
        )
        os.replace(tmp_path, path)

    @classmethod
    def load(cls, path: Path, job: JobSpec) -> CheckpointState:
        data = json.loads(path.read_text(encoding="utf-8"))
        expected_hash = job.canonical_hash()
        actual_hash = data.get("job_hash")
        if actual_hash != expected_hash:
            raise JobMismatchError(
                f"Checkpoint hash {actual_hash!r} does not match current job hash {expected_hash!r}"
            )
        return cls(**data)
