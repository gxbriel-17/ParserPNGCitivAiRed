"""Writable paths for the standalone Windows application."""
import os
from pathlib import Path


def standalone_data_dir() -> Path:
    return Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "ParserPNGCitivAiRed"


def tracking_database(repo_dir: Path, compiled: bool) -> Path:
    return standalone_data_dir() / "tracking_database.sqlite" if compiled else repo_dir / "tracking_database.sqlite"
