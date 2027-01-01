"""Pytest + pytest-qt verification for the PySide6 + Qt Quick (QML) desktop UI."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest
from PySide6.QtCore import qInstallMessageHandler

import app_qml
from ui_qml.controller import AppController


@pytest.fixture()
def qml_env(qapp, tmp_path: Path):
    msgs: list[str] = []

    def handler(_mode, _ctx, msg):
        msgs.append(msg)

    prev = qInstallMessageHandler(handler)
    try:
        ctrl = AppController(settings_path=tmp_path / "settings.json")
        engine, _ = app_qml.create_engine(ctrl)
        yield engine, ctrl, msgs, tmp_path
        for obj in engine.rootObjects():
            obj.close()
        qapp.processEvents()
    finally:
        qInstallMessageHandler(prev)


def test_qml_loads_and_navigates_without_errors(qml_env, qapp):
    engine, _ctrl, msgs, _tmp = qml_env
    assert len(engine.rootObjects()) == 1
    win = engine.rootObjects()[0]
    for idx in range(7):
        win.setProperty("currentPage", idx)
        qapp.processEvents()
    assert msgs == []


def test_theme_and_filter_settings_persistence(tmp_path: Path, qapp):
    settings_path = tmp_path / "settings.json"
    ctrl1 = AppController(settings_path=settings_path)
    ctrl1.darkMode = True
    ctrl1.gender = "Только девушки"
    ctrl1.strictGender = True
    ctrl1.setLevelPreset([1, 2, 4])
    assert ctrl1.saveSettings()

    ctrl2 = AppController(settings_path=settings_path)
    assert ctrl2.darkMode is True
    assert ctrl2.gender == "Только девушки"
    assert ctrl2.strictGender is True
    assert ctrl2.hasLevel(4) and not ctrl2.hasLevel(16)


def test_url_validation_and_blacklists_and_batch_queue(tmp_path: Path, qapp):
    ctrl = AppController(settings_path=tmp_path / "settings.json")
    ctrl.url = "https://invalid.example.com/foo"
    assert not ctrl.urlValid
    ctrl.url = "https://civitai.com/models/2641326/hassaku-anima?modelVersionId=111"
    assert ctrl.urlValid
    assert ctrl.detectedModelId == "2641326"
    assert ctrl.detectedVersionId == "111"

    added = ctrl.authorModel.addBulk("BadAuthor https://civitai.com/user/AnotherBad 99999")
    assert added == 3
    assert {"badauthor", "anotherbad", "99999"}.issubset(set(ctrl.authorModel.blocked_authors()))

    assert ctrl.promptModel.createCategory("CustomTest")
    ctrl.promptModel.setSearch("CustomTest")
    assert ctrl.promptModel.rowCount() == 1

    res = ctrl.batchModel.addUrls("https://civitai.com/models/100\nhttps://civitai.red/models/200")
    assert res == {"added": 2, "duplicates": 0}
    res2 = ctrl.batchModel.addUrls("https://civitai.com/models/100")
    assert res2 == {"added": 0, "duplicates": 1}


def test_qprocess_stdout_progress_and_stop(tmp_path: Path, qapp, qtbot):
    ctrl = AppController(settings_path=tmp_path / "settings.json")
    ctrl._reset_run_metrics("Test", "Running", True, 10.0)
    script = (
        "import json, sys, time; "
        "print('GUI_EVENT ' + json.dumps({'version': 1, 'type': 'run-progress', 'downloaded': 4, 'skipped': 1, 'api_items': 5}), flush=True); "
        "print('Test log line', flush=True); "
        "time.sleep(5)"
    )
    ctrl._start_qprocess(sys.executable, ["-u", "-c", script])
    qtbot.waitUntil(lambda: ctrl.downloadedCount == 4, timeout=4000)
    assert ctrl.skippedCount == 1
    assert ctrl.logModel.rowCount() >= 1
    ctrl.stopProcess()
    qtbot.waitUntil(lambda: not ctrl.running, timeout=5000)
