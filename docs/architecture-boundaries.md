# Architecture & Module Boundaries (Issue #24)

This document defines the incremental modular boundaries introduced without rewriting the downloader or breaking backward compatibility.

## Stability Contracts (Preserved)
- **CLI & `JobSpec`**: `core/contracts.py` + `core/downloader_args.py` remain the single typed contract between Desktop UI and `CivitAI_Image_grabber_upstream/civit_image_downloader.py`.
- **`GUI_EVENT`**: JSON-lines stdout protocol (`download-count`, `primary-count`, `stage-progress`, `zip-progress`) remains stable.
- **SQLite Schemas**: `tracking_database.sqlite` (`tracked_images`, `image_tags`), `.batch-tracking.sqlite3`, and `.gallery-recovery.sqlite3` maintain additive, backward-compatible migrations.
- **GPL Upstream**: `CivitAI_Image_grabber_upstream/` continues to invoke `core/*` helpers via thin integration hooks while keeping upstream orchestration self-contained.

## `core/*` Module Responsibilities
- `core/contracts.py`, `core/downloader_args.py`: Immutable job/filter contracts and deterministic CLI translation.
- `core/settings_store.py`, `core/presets.py`: Validated atomic configuration and preset persistence (no secrets).
- `core/api_rate_limiter.py`, `core/adaptive_cdn.py`: Separate API throttling vs CDN worker concurrency.
- `core/http_security.py`, `core/validator.py`, `core/dedup.py`: URL/redirect safety, image structure validation, and content hashing.
- `core/disk_space.py`: Volume capacity forecasting, concurrent byte reservation, and `ENOSPC` safe pause.
- `core/strategies.py`, `core/tag_search.py`: Version traversal strategies and global tag search scoping.
- `core/batch_download.py`, `core/gallery_recovery.py`: Durable batch manifest/recovery and post cache.
- `core/collection_audit.py`, `core/collection_update.py`, `core/collection_manager.py`, `core/filter_preview.py`: Non-destructive collection inspection, incremental updates, inventory, and dry-run filter preview.
- `core/model_title.py`: Shared Civitai model/version title resolution outside GUI/Tkinter classes.
