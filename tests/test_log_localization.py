from core.log_localization import localize_log


def test_localization_preserves_identifiers_and_paths():
    line = "2027-01-02 12:00:00,123 - INFO - API page batch result: downloaded=10, skipped=3, scheduled=10"
    assert localize_log(line) == "2027-01-02 12:00:00,123 - ИНФО - Страница API · скачано 10 · пропущено 3 · запланировано 10"
    assert localize_log("Output Directory: H:/Gallery") == "Папка сохранения: H:/Gallery"
    assert localize_log("https://example.org/raw") == "https://example.org/raw"
