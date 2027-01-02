from io import BytesIO
from urllib.error import HTTPError

from core import tag_catalog as catalog
from ui_qml.controller import AppController


def test_catalog_observed_pairs_and_ambiguity(tmp_path):
    tags = catalog.image_tags([{"tags": [{"id": 4, "name": "anime"},
                                         {"id": 8, "name": "Anime"},
                                         {"id": 9, "name": "anime girl"},
                                         {"id": True, "name": "bad"}]}])
    assert [r["id"] for r in catalog.search_catalog(tags, " ANIME ")] == ["4", "8", "9"]
    assert catalog.search_catalog(tags, "") == []
    path = tmp_path / "catalog.json"
    catalog.save_catalog(path, tags, "cursor")
    assert catalog.load_cursor(path) == "cursor"
    assert catalog.load_catalog(path)["8"] == "Anime"


def test_controller_selects_ids_without_changing_numeric_workflow(tmp_path, qapp):
    ctrl = AppController(settings_path=tmp_path / "settings.json")
    assert {"id": "4", "name": "anime"} in ctrl.findImageTags("anime")
    ctrl.globalTags = "66"
    ctrl.addImageTag("4")
    ctrl.addImageTag("4")
    assert ctrl.globalTags == "66, 4"
    ctrl.addImageTag("999999999")
    assert ctrl.globalTags == "66, 4"


def test_rate_limit_stops_requests_and_respects_retry(monkeypatch):
    class Opener:
        def open(self, request, timeout):
            raise HTTPError(request.full_url, 429, "limited", {"Retry-After": "30"}, BytesIO())
    monkeypatch.setattr(catalog, "build_opener", lambda *_: Opener())
    monkeypatch.setattr(catalog, "_retry_until", 0)
    found, cursor, error = catalog.fetch_tag_sample("old")
    assert found == {} and cursor == "old" and "429" in error
    assert "РџРѕР·Р¶Рµ" not in catalog.fetch_tag_sample()[2]  # cooldown returns without network
    assert catalog._retry_until > 0
    monkeypatch.setattr(catalog, "_retry_until", 0)


def test_fetch_paginates_and_keeps_real_ids(monkeypatch):
    import json
    calls = []

    class Opener:
        def open(self, request, timeout):
            calls.append(request)
            data = {"items": [{"tags": [{"id": len(calls), "name": "tag"}]}],
                    "metadata": {"nextCursor": str(len(calls))}}
            return BytesIO(json.dumps(data).encode())
    monkeypatch.setattr(catalog, "build_opener", lambda *_: Opener())
    monkeypatch.setattr(catalog.time, "sleep", lambda _: None)
    monkeypatch.setattr(catalog, "_retry_until", 0)
    tags, cursor, error = catalog.fetch_tag_sample(api_key="secret", pages=2)
    assert tags == {"1": "tag", "2": "tag"} and cursor == "2" and not error
    assert "cursor=1" in calls[1].full_url
    assert calls[0].get_header("Authorization") == "Bearer secret"
    assert "secret" not in calls[0].full_url
    found_multi, _, _ = catalog.fetch_tag_sample(pages=1, browsing_level=31)
    assert "browsingLevel=31" in calls[-1].full_url
    assert found_multi == {"3": "tag"}


def test_controller_exposes_catalog_count_and_status(tmp_path, qapp):
    ctrl = AppController(settings_path=tmp_path / "settings.json")
    assert ctrl.tagCatalogCount > 0
    assert str(ctrl.tagCatalogCount) in ctrl.tagCatalogStatus
