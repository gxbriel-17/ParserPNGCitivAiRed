# Границы модулей

- `core/contracts.py`, `core/downloader_args.py` — JobSpec и перевод в CLI.
- `core/version_strategy.py`, `core/gallery_query.py` — порядок версий и запросы.
- `core/gallery_recovery.py`, `core/batch_queue_store.py` — восстановление.
- `core/validator.py`, `core/content_index.py` — проверка и учёт содержимого.
- `core/disk_budget.py` — резерв места для записи.
- `core/api_rate_limiter.py`, `core/cdn_concurrency.py`, `core/cdn_http.py` — сеть.
- `core/collection_audit.py`, `core/collection_catalog.py` — обслуживание коллекций.
- `core/model_title.py` — получение названия без зависимости от Qt.
- `ui_qml/controller.py` — связь QML с процессами и состоянием.
- `CivitAI_Image_grabber_upstream/civit_image_downloader.py` — оркестрация загрузки.

CLI, GUI_EVENT, схемы SQLite и формат настроек сохраняют совместимость.
