# ULTRA: исходный аудит #14–25

База master fa456b1. PR #12 (17dc0ee) открыт, Windows CI SUCCESS.
PR #13 открыт поверх #12. Для текущего PR ветка создана от master и
продвинута до #12, чтобы не повторять исправления. До слияния #12
целевой веткой PR остаётся feat/issue-11-audit.

| Issue | Уже есть / проверено по коду | Осталось | Компоненты | Зависимости |
|---|---|---|---|---|
| 15 | Атомарные настройки, .bak; batch snapshot и in_progress в Tk | Автовосстановление backup, безопасный manifest и предупреждения | settings_store, batch_download, GUI | 20, 14 |
| 20 | Проверка свободного места перед записью файла | Резерв параллельных записей, ENOSPC, лимит ответа, ZIP | downloader, ZIP, batch | 15 |
| 16 | #12 проверяет декодирование; ZIP хранит SHA-256 | Индекс одинакового содержимого с provenance и отчёт | validator, SQLite, ZIP | 15 |
| 14 | В QML-ветке есть combined/balanced; Tk batch принудительно balanced | publishedAt и последовательный режим, счётчики | contracts, CLI, downloader, GUI | 15 |
| 25 | gallery_tag_ids и поиск моделей существуют | Глобальный поиск изображений, проверка API и AND/OR | JobSpec, API, GUI | 14 |
| 17 | GalleryRecoveryStore и repair_downloads | Read-only аудит и экспорт, выборочное исправление | recovery, SQLite, GUI | 16 |
| 18 | Повторный scan и tracking | Действие обновления коллекций и прогресс | batch, GUI | 17, 14 |
| 19 | Есть production matcher | Preview без CDN и изменения истории | downloader, GUI | 14 |
| 21 | API limiter и фиксированный CDN semaphore | Адаптивный CDN режим и метрики | downloader | 20 |
| 22 | QML-ветка имеет профили фильтров | Полные пресеты и импорт/экспорт | settings, JobSpec, GUI | 14 |
| 23 | QML-ветка имеет очередь и разделы | Менеджер коллекций, адаптация навигации | QML, SQLite | 17, 18 |
| 24 | core содержит самостоятельные компоненты | Выделять только части с проверяемой пользой | core, downloader | по мере внедрения |

Baseline master: 104 теста, 43 подтеста прошли. Baseline PR #12:
112 тестов, 57 подтестов и Node policy suite прошли. Живой API и
Windows DPI этим не проверены. QML и #13 остаются отдельными открытыми
ветками, их изменения не считаются частью master.
