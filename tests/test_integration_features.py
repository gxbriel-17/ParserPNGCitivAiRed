import csv
import json
from pathlib import Path

import pytest

from core.collection_audit import export_audit_report
from core.tag_catalog import resolve_tag_text, save_catalog, load_cursor


def test_tag_names_require_unambiguous_matches_and_keep_numeric_ids(tmp_path):
    tags = {"4": "anime", "5": "portrait", "6": "portrait"}
    assert resolve_tag_text(tags, "#anime #4") == (["4"], [])
    assert resolve_tag_text(tags, "#anime #portrait #unknown") == (["4"], ["portrait", "unknown"])
    save_catalog(tmp_path / "tags.json", tags, "cursor", 31)
    assert load_cursor(tmp_path / "tags.json", 31) == "cursor"
    assert load_cursor(tmp_path / "tags.json", 1) == ""


def test_audit_exports_outside_collection_and_escapes_csv(tmp_path):
    root = tmp_path / "gallery"
    root.mkdir()
    report = {"root": str(root), "findings": [{"kind": "corrupt", "path": "=1+1", "detail": "bad"}]}
    with pytest.raises(ValueError):
        export_audit_report(report, root / "report.json")
    export_audit_report(report, tmp_path / "report.json")
    assert json.loads((tmp_path / "report.json").read_text(encoding="utf-8")) == report
    export_audit_report(report, tmp_path / "report.csv", "csv")
    with (tmp_path / "report.csv").open(encoding="utf-8-sig", newline="") as stream:
        assert list(csv.reader(stream))[1][1] == "'=1+1"


def test_saved_tag_queries_roundtrip(tmp_path, qapp):
    from ui_qml.controller import AppController
    path = tmp_path / "settings.json"
    ctrl = AppController(settings_path=path)
    assert ctrl.addImageTagText("#anime #66") == ""
    ctrl.globalTagMode = "or"
    ctrl.saveTagQuery("РўРµСЃС‚")
    restored = AppController(settings_path=path)
    restored.applyTagQuery("РўРµСЃС‚")
    assert restored.globalTags == "4, 66"
    assert restored.globalTagMode == "or"
    assert restored.addImageTagText("#unknown")
    restored.removeTagQuery("РўРµСЃС‚")
    assert restored.tagQueryNames == []
