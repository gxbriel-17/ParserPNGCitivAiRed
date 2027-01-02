# Приёмка интеграции

База проверки — master `215114b`. Интеграционный [PR #53](https://github.com/gxbriel-17/ParserPNGCitivAiRed/pull/53) содержит дополнительные исправления. На момент повторной сверки GitHub все 14 Issues уже имели статус closed. PR #12 был объединён, остальные рассмотренные PR закрыты без merge. Содержимое QML-цепочки присутствует в истории master. Статус closed сам по себе не подтверждает приёмку.

## Результаты по задачам

Для всех строк CI означает Windows CI интеграционного PR после его запуска. Локально выполнены Python-тесты и JS policy suite. Состояние master указано для базы выше. Исправления этого этапа находятся в интеграционной ветке до merge.

| Issue | Реализация и основные файлы | Проверка | Windows QA | Master |
|---|---|---|---|---|
| #9 | gallery_policy, author_blocklist, gallery_recovery, JS policy | Общие fixtures, тесты scope и авторов | Малая живая загрузка, Chrome вручную не проверен | Основа есть |
| #11 | docs/issue-11-audit.md, фильтры, recovery, ZIP, QML | Python и JS suite, историческая матрица 25/20/10 | Частично, полная ручная приёмка Chrome и UI остаётся | Основа есть, головная приёмка не завершена |
| #14 | version_strategy, gallery_query, BatchPage | test_version_strategy, test_gallery_pagination | API модели 7240 вернул publishedAt, живая полная матрица стратегий не пройдена | Основа есть |
| #15 | settings_store, batch_queue_store, batch_download | test_recovery_disk_safety, test_settings_store | Аварийное отключение питания не воспроизводилось | Основа есть |
| #16 | validator, content_index, collection_audit | test_content_integrity, test_organizer_validator | Проверены локальные fixtures | Основа есть |
| #17 | collection_audit, audit_collection, CollectionsPage | CSV/JSON, границы путей, выбор поста и карантин | CLI аудита в standalone | Основа есть, выборочный ремонт в ветке |
| #18 | collection_catalog, controller, downloader | Тесты каталога и recovery | Полный цикл обновления существующей коллекции вручную остаётся | Основа есть |
| #19 | downloader, controller | Preview без записи, production matcher | Standalone выборка 25 кандидатов | Основа есть |
| #20 | disk_budget, atomic writer, recovery | Тесты ENOSPC и резервирования | Реальный заполненный том не проверен | Основа есть |
| #21 | cdn_concurrency, cdn_http, RunStatusPanel | test_cdn_concurrency, сетевой замер ниже | Живой CDN, четыре файла | Основа есть, диагностика в ветке |
| #22 | download_presets, controller | test_job_contracts, test_qml_app | Полный ручной цикл пресетов остаётся | Основа есть |
| #23 | QML pages, Theme, RunStatusPanel | test_qml_app, нативные снимки | Снимки 1440×900 и 1280×720, физические DPI не проверены | Основа есть |
| #24 | model_title, docs/architecture-boundaries.md | test_model_info, test_contracts | GUI и worker standalone запускаются | Основа есть, выделение model_title в ветке |
| #25 | tag_catalog, tag_search, DownloadPage, build_qml_windows | test_tag_catalog, test_tag_search, сохранение запросов | Standalone содержит seed, preview и поиск ID | Основа есть, сохранение запросов в ветке |

## Windows и сеть

- Собран Nuitka standalone x64 с PySide6/QML. Проверен запуск окна в изолированных LOCALAPPDATA и APPDATA. Проверены команды worker download, audit и zip.
- После последних изменений standalone собран повторно. Снимок ниже сделан непосредственно из запущенного app_qml.exe.
- Реальная загрузка модели 7240 в отдельную временную папку сохранила два изображения. ZIP содержал оба файла и manifest.json, `ZipFile.testzip()` вернул None.
- Live preview получил 25 кандидатов без сохранения изображений. Проверена пакетная загрузка двух моделей и поиск по числовому тегу через QProcess в исходной QML-версии.
- Сравнение CDN на четырёх одинаковых URL и 370101 байте дало 2,687 с с одним worker и 0,766 с с адаптивным пределом 4. Обе попытки завершились без ошибок. Замер единичный, порядок последовательный, влияние сетевого кеша не исключено.
- Публичный API модели 7240 вернул HTTP 200 и publishedAt для версий. Полнота глобального справочника тегов не гарантируется. Внутренний tRPC в предыдущем исследовании возвращал 401.

## Снимки

![Windows standalone](design/windows-standalone.png)

Снимки сделаны нативным Qt на Windows. Коллекции и прогресс используют демонстрационные данные. Размеры окна задавались приложением, физическое переключение DPI 100/125/150% не проводилось.

![Фильтры 1440×900](design/windows-1440-filters.png)

![Прогресс и журнал 1280×720](design/windows-1280-progress.png)

![Коллекции](design/windows-collections.png)

![Поиск по тегам](design/windows-tags.png)

## Ограничения

Полный ручной прогон Chrome Extension, физическая DPI-матрица, испытание настоящего заполненного тома и аварийного отключения питания остаются открытыми. Справочник тегов пополняется выборками. Результаты небольшой выборки и одиночного сетевого замера не гарантируют поведение всей галереи.

## Порядок интеграции

Использована существующая QML-цепочка до работ по ядру, поскольку master уже содержал её изменения. Повторное слияние конкурирующих Tk-веток создало бы дубли. Детали сравнения PR сохранены в [integration-pr-audit.md](integration-pr-audit.md).
