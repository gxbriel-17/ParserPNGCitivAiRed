import asyncio
import logging
from types import SimpleNamespace
from unittest.mock import AsyncMock

from core.version_strategy import publication_order


def test_publication_order_ignores_updates_and_handles_missing_dates():
    versions = [
        {"id": 4, "publishedAt": "2023-01-01T00:00:00Z", "updatedAt": "2026-01-01"},
        {"id": 3, "publishedAt": "2024-01-01T01:00:00+01:00"},
        {"id": 2, "publishedAt": "2024-01-01T00:00:00Z"},
        {"id": 1, "publishedAt": "invalid", "createdAt": "2027-01-01"},
        {"id": 3}, None, {"id": True},
    ]
    assert [v["id"] for v in publication_order(versions)] == [2, 3, 4, 1]
