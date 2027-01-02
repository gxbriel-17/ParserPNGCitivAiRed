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
    for idx in range(8):
        win.setProperty("currentPage", idx)
        qapp.processEvents()
    assert [msg for msg in msgs if not msg.startswith('QFontDatabase: Cannot find font directory')] == []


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


def test_batch_paths_are_independent_and_persist(tmp_path: Path, qapp):
    settings = tmp_path / "settings.json"
    ctrl = AppController(settings_path=settings)
    ctrl.outputDir = str(tmp_path / "downloads")
    assert ctrl.batchOutputDir == ctrl.outputDir
    ctrl.setBatchOutputDir(str(tmp_path / "downloads_rebuild"))
    ctrl._batch_source_dir = str(tmp_path / "source")
    assert ctrl.saveSettings()

    restored = AppController(settings_path=settings)
    assert restored.batchOutputDir == str(tmp_path / "downloads_rebuild")
    assert restored.batchSourceDir == str(tmp_path / "source")
    restored.useMainBatchFolder()
    assert restored.batchOutputDir == restored.outputDir


def test_settings_autosave_and_restore(tmp_path: Path, qapp, qtbot):
    path = tmp_path / "settings.json"
    ctrl = AppController(settings_path=path)
    ctrl.imageLimit = "2468"
    ctrl.workers = 12
    ctrl.gender = "Только девушки"
    ctrl.orientation = "Портрет"
    ctrl.setLevelPreset([1, 2, 4])
    ctrl.apiKey = "secret-session-only"
    qtbot.waitUntil(lambda: path.exists(), timeout=4000)
    restored = AppController(settings_path=path)
    assert restored.imageLimit == "2468"
    assert restored.workers == 12
    assert restored.gender == "Только девушки"
    assert restored.orientation == "Портрет"
    assert restored.hasLevel(4) and not restored.hasLevel(8)
    assert not restored.hasApiKey
    assert "secret-session-only" not in path.read_text(encoding="utf-8")


def test_incomplete_numeric_edit_does_not_block_other_settings(tmp_path: Path, qapp, qtbot):
    path = tmp_path / "settings.json"
    ctrl = AppController(settings_path=path)
    ctrl.imageLimit = "42"
    assert ctrl.saveSettings()
    ctrl.imageLimit = ""
    ctrl.workers = 9
    qtbot.waitUntil(lambda: AppController(settings_path=path).workers == 9, timeout=4000)
    assert AppController(settings_path=path).imageLimit == "0"
    ctrl.imageLimit = "999999"
    ctrl.workers = 10
    qtbot.waitUntil(lambda: AppController(settings_path=path).workers == 10, timeout=4000)
    assert AppController(settings_path=path).imageLimit == "0"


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


def test_batch_queue_survives_restart_and_edits(tmp_path: Path, qapp):
    settings = tmp_path / "settings.json"
    first = AppController(settings_path=settings)
    first.batchModel.addUrls(
        "https://civitai.red/models/100 https://civitai.com/models/200?modelVersionId=3"
    )
    first.batchModel.update_row(0, status="running", files_count=2)
    first.batchModel.update_row(1, status="done", files_count=8, title="Example")
    restored = AppController(settings_path=settings)
    rows = restored.batchModel.items()
    assert [(r.status, r.files_count) for r in rows] == [("pending", 2), ("done", 8)]
    assert rows[1].title == "Example"
    assert restored.batchModel.addUrls("https://civitai.com/models/100")["duplicates"] == 1
    restored.batchModel.removeAt(0)
    assert len(AppController(settings_path=settings).batchModel.items()) == 1
    restored.batchModel.clear()
    assert AppController(settings_path=settings).batchModel.items() == []


def test_filter_profiles_persist_and_reset_only_additional_filters(tmp_path: Path, qapp):
    path = tmp_path / "settings.json"
    ctrl = AppController(settings_path=path)
    ctrl.gender = "Только девушки"
    ctrl.orientation = "Портрет"
    ctrl.strictGender = True
    ctrl.minWidth = "768"
    ctrl.includeWords = "portrait"
    ctrl.setLevelPreset([1, 2])
    assert ctrl.saveFilterProfile("Портреты")
    ctrl.resetAdditionalFilters()
    assert ctrl.minWidth == "0" and ctrl.includeWords == ""
    assert ctrl.gender == "Только девушки" and ctrl.strictGender
    restored = AppController(settings_path=path)
    assert restored.filterProfiles == ["Портреты"]
    assert restored.applyFilterProfile("портреты")
    assert restored.minWidth == "768" and restored.includeWords == "portrait"
    assert restored.hasLevel(2) and not restored.hasLevel(4)
    assert restored.deleteFilterProfile("Портреты")
    assert AppController(settings_path=path).filterProfiles == []


def test_invalid_filter_profile_does_not_replace_saved_profile(tmp_path: Path, qapp):
    ctrl = AppController(settings_path=tmp_path / "settings.json")
    assert ctrl.saveFilterProfile("Default")
    ctrl.setLevelPreset([])
    assert not ctrl.saveFilterProfile("Default")
    assert ctrl.applyFilterProfile("Default")
    assert ctrl.hasLevel(1)


def test_storage_preview_checks_existing_parent_without_creating_folders(tmp_path: Path, qapp, qtbot):
    ctrl = AppController(settings_path=tmp_path / "settings.json")
    destination = tmp_path / "new" / "gallery"
    preview = ctrl.outputPathPreview(str(destination))
    assert preview == str(destination)
    ctrl.inspectStorage(preview)
    qtbot.waitUntil(lambda: "Свободно" in ctrl.storageInfo(preview), timeout=4000)
    assert not destination.parent.exists()
    file = tmp_path / "file.txt"
    file.write_text("test", encoding="utf-8")
    ctrl.inspectStorage(str(file))
    qtbot.waitUntil(lambda: "Не удалось" in ctrl.storageInfo(str(file)), timeout=4000)


def test_corrupt_batch_queue_is_preserved(tmp_path: Path, qapp):
    queue = tmp_path / "batch_queue.json"
    queue.write_text("{broken", encoding="utf-8")
    ctrl = AppController(settings_path=tmp_path / "settings.json")
    assert "Не удалось прочитать" in ctrl.batchStorageStatus
    ctrl.batchModel.addUrls("https://civitai.com/models/123")
    assert queue.read_text(encoding="utf-8") == "{broken"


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


def test_status_panel_tracks_real_engine_events(tmp_path: Path, qapp):
    ctrl = AppController(settings_path=tmp_path / "settings.json")
    ctrl._reset_run_metrics("Загрузка галереи", "Подготовка", True, 500)
    ctrl._run_mode = "single"
    ctrl._handle_line('GUI_EVENT {"type":"primary-count","count":12}')
    ctrl._handle_line('GUI_EVENT {"type":"download-count","count":12}')
    assert ctrl.downloadedCount == 12 and ctrl.progressValue == 12
    ctrl._handle_line('GUI_EVENT {"type":"page-progress","page":3,"downloaded":12,"skipped":4,"api_items":16}')
    assert (ctrl.pageCount, ctrl.skippedCount, ctrl.apiItemsCount) == (3, 4, 16)
    ctrl._handle_line('GUI_EVENT {"type":"stage-progress","stage":"carousels","done":2,"total":7,"files_per_second":1.5}')
    assert (ctrl.stageDone, ctrl.stageTotal, ctrl.stageRate) == (2, 7, 1.5)
    assert ctrl.stageName == "Проверка каруселей"
    assert ctrl.primaryLimit == 500
    ctrl._handle_line('GUI_EVENT {"type":"page-progress","page":4,"downloaded":120,"skipped":8,"api_items":200}')
    assert ctrl.downloadedCount == 12  # Page totals can include old files.
    ctrl._handle_line('GUI_EVENT {"type":"primary-count","count":10}')
    assert ctrl.primaryCount == 10
    ctrl._handle_line('GUI_EVENT {"type":"repair-index","matched":7,"total":20,"pages":2}')
    assert (ctrl.stageDone, ctrl.stageTotal) == (7, 20)
    ctrl._handle_line('GUI_EVENT {"type":"repair-folder","done":3,"total":5}')
    assert (ctrl.stageDone, ctrl.stageTotal) == (2, 5)


def test_filter_summary_is_visible_and_aggregates_batch_results(tmp_path: Path, qapp):
    ctrl = AppController(settings_path=tmp_path / "settings.json")
    ctrl._reset_run_metrics("Пакетная загрузка", "", True, 2)
    event = 'GUI_EVENT {"type":"scan-summary","filter_statistics":{"blacklist":{"Драконы":2},"gender":{"unknown":1},"empty":1}}'
    ctrl._handle_line(event)
    ctrl._handle_line(event)
    assert "Драконы: 2" in ctrl.filterSummary
    ctrl._filter_summary_received = False
    ctrl._handle_line(event)
    assert "Драконы: 4" in ctrl.filterSummary
    ctrl._reset_run_metrics("Загрузка галереи", "", True, 1)
    assert ctrl.filterSummary == ""

def test_qml_version_strategy_and_progress_persist(tmp_path: Path, qapp):
    ctrl = AppController(settings_path=tmp_path / "settings.json")
    ctrl.versionDistribution = "Сначала новые версии"
    ctrl.saveSettings()
    restored = AppController(settings_path=tmp_path / "settings.json")
    assert restored.versionDistribution == "Сначала новые версии"
    restored._handle_line('GUI_EVENT {"version":1,"type":"version-progress","position":2,"total":4,"name":"v2"}')
    assert "2/4" in restored._status_text

def test_update_reuses_existing_folder_and_keeps_resume(tmp_path: Path, qapp, monkeypatch):
    ctrl = AppController(settings_path=tmp_path / "settings.json")
    folder = tmp_path / "Model_ID_Search" / "Example [123]"
    folder.mkdir(parents=True)
    ctrl.url = "https://civitai.com/models/123"
    ctrl.outputDir = str(tmp_path)
    calls = []
    monkeypatch.setattr(ctrl, "_start_qprocess", lambda program, args, **kwargs: calls.append(args))
    ctrl.startCollectionUpdate()
    assert calls
    args = calls[0]
    assert args[args.index("--folder_name") + 1] == folder.name
    assert args[args.index("--redownload") + 1] == "2"
    assert "--restart_scan" not in args

def test_download_presets_roundtrip_and_exclude_secrets(tmp_path: Path, qapp):
    ctrl = AppController(settings_path=tmp_path / "settings.json")
    ctrl.versionDistribution = "Сначала новые версии"
    ctrl.apiKey = "secret-token"
    assert ctrl.saveDownloadPreset("Test")
    restored = AppController(settings_path=tmp_path / "settings.json")
    restored.versionDistribution = "Общая галерея"
    assert restored.applyDownloadPreset("Test")
    assert restored.versionDistribution == "Сначала новые версии"
    assert "secret-token" not in (tmp_path / "settings.json").read_text(encoding="utf-8")
    assert restored.renameDownloadPreset("Test", "Renamed")
    assert restored.deleteDownloadPreset("Renamed")

def test_russian_log_and_file_details(tmp_path: Path, qapp):
    ctrl = AppController(settings_path=tmp_path / "settings.json")
    ctrl._handle_line('GUI_EVENT {"type":"file-detail","image_id":"123","post_id":45,"path":"H:/123.png","carousel_extra":true}')
    assert "Докачан кадр 123" in ctrl.logModel.data(ctrl.logModel.index(0, 0))
    ctrl.logModel.append("Output Directory: H:/Gallery")
    assert ctrl.logModel.data(ctrl.logModel.index(1, 0)) == "Папка сохранения: H:/Gallery"
    ctrl.logModel.setOriginal(True)
    assert ctrl.logModel.data(ctrl.logModel.index(1, 0)) == "Output Directory: H:/Gallery"


def test_download_modes_have_independent_start_conditions(qml_env, qapp):
    from PySide6.QtCore import QObject
    engine, ctrl, msgs, _tmp = qml_env
    window = engine.rootObjects()[0]
    page = window.findChild(QObject, "downloadPage")
    assert page is not None
    ctrl.url = "https://civitai.com/models/123"
    ctrl.globalTags = ""
    assert page.property("canStartCurrent")
    page.setProperty("tagMode", True)
    qapp.processEvents()
    assert not page.property("canStartCurrent")
    ctrl.globalTags = "4"
    qapp.processEvents()
    assert page.property("canStartCurrent")
    ctrl.url = ""
    page.setProperty("tagMode", False)
    qapp.processEvents()
    assert not page.property("canStartCurrent")
    assert [msg for msg in msgs if not msg.startswith("QFontDatabase: Cannot find font directory")] == []


def test_selected_tag_labels_and_removal(tmp_path, qapp):
    ctrl = AppController(settings_path=tmp_path / "settings.json")
    ctrl.globalTags = "4, 66"
    assert ctrl.selectedImageTags == [{"id": "4", "name": "anime"}, {"id": "66", "name": "person"}]
    ctrl.removeImageTag("4")
    assert ctrl.globalTags == "66"


def test_tag_download_displays_configured_limit(tmp_path, qapp, monkeypatch):
    ctrl = AppController(settings_path=tmp_path / "settings.json")
    ctrl.imageLimit = "50"
    ctrl.globalTags = "4"
    monkeypatch.setattr(ctrl, "_start_qprocess", lambda *args, **kwargs: None)
    ctrl.startGlobalTagSearch()
    assert ctrl.primaryLimit == 50
