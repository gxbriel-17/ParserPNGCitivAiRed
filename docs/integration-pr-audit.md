# Интеграционный аудит PR

Повторная сверка после обновления master до `215114b` показала, что все перечисленные PR закрыты. #12 объединён через GitHub. QML-цепочка #27–29, #31–32, #34–37, #39–43 и #48 входит в историю master. Остальные перечисленные PR закрыты без merge. Решения ниже отражают сравнение до изменения статусов.

База master fa456b15b6bb6f0afd05f1ae4fd9dd6ec8f77bb1. Срез GitHub 2027-01-02.

Проверены base/head, статус CI, mergeability и diff каждого PR. Сравнение истории выполнялось через git merge-base и git log --cherry-pick. Содержимое конфликтующих альтернатив оценено по затронутым модулям. Отсутствие общей истории не доказывает отсутствие функции.

| PR | Base → head | CI | Mergeability | Diff файлов | Решение |
|---|---|---|---|---:|---|
| [#10](https://github.com/gxbriel-17/ParserPNGCitivAiRed/pull/10) | `master` → `feat/gallery-integrity-author-blacklist` | FAILURE | CONFLICTING / DIRTY | 17 | Старый конфликтующий вариант; сравнить политику scope с #12. |
| [#12](https://github.com/gxbriel-17/ParserPNGCitivAiRed/pull/12) | `master` → `feat/issue-11-audit` | SUCCESS | MERGEABLE / CLEAN | 37 | Сохранить QML-цепочку; повторно не сливать. |
| [#13](https://github.com/gxbriel-17/ParserPNGCitivAiRed/pull/13) | `feat/issue-11-audit` → `feat/issue-11-prompt-gender-filters` | нет | MERGEABLE / CLEAN | 10 | Строгий фильтр перенесён в core/prompt_filters; Tk не переносить. |
| [#26](https://github.com/gxbriel-17/ParserPNGCitivAiRed/pull/26) | `feat/pyside6-qml-ui` → `feat/issue-11-qml-recovery` | нет | MERGEABLE / CLEAN | 18 | Профили и StorageInfo присутствуют в QML-цепочке. |
| [#27](https://github.com/gxbriel-17/ParserPNGCitivAiRed/pull/27) | `feat/issue-11-audit` → `feat/ultra-15-20-recovery-disk` | нет | MERGEABLE / CLEAN | 11 | Сохранить QML-цепочку; повторно не сливать. |
| [#28](https://github.com/gxbriel-17/ParserPNGCitivAiRed/pull/28) | `feat/ultra-15-20-recovery-disk` → `feat/ultra-16-content-integrity` | нет | MERGEABLE / CLEAN | 7 | Сохранить QML-цепочку; повторно не сливать. |
| [#29](https://github.com/gxbriel-17/ParserPNGCitivAiRed/pull/29) | `feat/ultra-16-content-integrity` → `feat/ultra-14-version-strategies` | нет | MERGEABLE / CLEAN | 10 | Сохранить QML-цепочку; повторно не сливать. |
| [#30](https://github.com/gxbriel-17/ParserPNGCitivAiRed/pull/30) | `master` → `feat/issue-15-20-recovery-disk-safety` | SUCCESS | MERGEABLE / CLEAN | 9 | Альтернатива recovery/disk_budget в #27. |
| [#31](https://github.com/gxbriel-17/ParserPNGCitivAiRed/pull/31) | `feat/ultra-14-version-strategies` → `feat/qml-only-interface` | SUCCESS | MERGEABLE / CLEAN | 56 | Сохранить QML-цепочку; повторно не сливать. |
| [#32](https://github.com/gxbriel-17/ParserPNGCitivAiRed/pull/32) | `feat/qml-only-interface` → `feat/ultra-25-global-tag-search` | SUCCESS | MERGEABLE / CLEAN | 8 | Сохранить QML-цепочку; повторно не сливать. |
| [#33](https://github.com/gxbriel-17/ParserPNGCitivAiRed/pull/33) | `master` → `feat/issue-16-integrity-dedup` | FAILURE | MERGEABLE / UNSTABLE | 11 | Альтернатива content_index/validator в #28. |
| [#34](https://github.com/gxbriel-17/ParserPNGCitivAiRed/pull/34) | `feat/ultra-25-global-tag-search` → `feat/ultra-17-collection-audit` | SUCCESS | MERGEABLE / CLEAN | 7 | Сохранить QML-цепочку; повторно не сливать. |
| [#35](https://github.com/gxbriel-17/ParserPNGCitivAiRed/pull/35) | `feat/ultra-17-collection-audit` → `feat/ultra-18-collection-update` | SUCCESS | MERGEABLE / CLEAN | 8 | Сохранить QML-цепочку; повторно не сливать. |
| [#36](https://github.com/gxbriel-17/ParserPNGCitivAiRed/pull/36) | `feat/ultra-18-collection-update` → `feat/ultra-19-filter-preview` | SUCCESS | MERGEABLE / CLEAN | 5 | Сохранить QML-цепочку; повторно не сливать. |
| [#37](https://github.com/gxbriel-17/ParserPNGCitivAiRed/pull/37) | `feat/ultra-19-filter-preview` → `feat/ultra-21-adaptive-cdn` | SUCCESS | MERGEABLE / CLEAN | 9 | Сохранить QML-цепочку; повторно не сливать. |
| [#38](https://github.com/gxbriel-17/ParserPNGCitivAiRed/pull/38) | `master` → `feat/issue-14-download-strategies` | SUCCESS | MERGEABLE / CLEAN | 7 | Альтернатива version_strategy в #29. |
| [#39](https://github.com/gxbriel-17/ParserPNGCitivAiRed/pull/39) | `feat/ultra-21-adaptive-cdn` → `feat/ultra-22-download-presets` | SUCCESS | MERGEABLE / CLEAN | 5 | Сохранить QML-цепочку; повторно не сливать. |
| [#40](https://github.com/gxbriel-17/ParserPNGCitivAiRed/pull/40) | `feat/ultra-22-download-presets` → `feat/ultra-23-collections-qml` | SUCCESS | MERGEABLE / CLEAN | 9 | Сохранить QML-цепочку; повторно не сливать. |
| [#41](https://github.com/gxbriel-17/ParserPNGCitivAiRed/pull/41) | `feat/ultra-23-collections-qml` → `feat/ultra-24-gallery-components` | SUCCESS | MERGEABLE / CLEAN | 3 | Сохранить QML-цепочку; повторно не сливать. |
| [#42](https://github.com/gxbriel-17/ParserPNGCitivAiRed/pull/42) | `feat/ultra-24-gallery-components` → `feat/qml-disk-forecast` | SUCCESS | MERGEABLE / CLEAN | 1 | Сохранить QML-цепочку; повторно не сливать. |
| [#43](https://github.com/gxbriel-17/ParserPNGCitivAiRed/pull/43) | `feat/qml-disk-forecast` → `feat/qml-compact-russian-log` | SUCCESS | MERGEABLE / CLEAN | 15 | Сохранить QML-цепочку; повторно не сливать. |
| [#44](https://github.com/gxbriel-17/ParserPNGCitivAiRed/pull/44) | `master` → `feat/issue-25-tag-search` | SUCCESS | MERGEABLE / CLEAN | 7 | Альтернатива tag_search в #32/#48. |
| [#45](https://github.com/gxbriel-17/ParserPNGCitivAiRed/pull/45) | `master` → `feat/issue-17-collection-audit` | FAILURE | MERGEABLE / UNSTABLE | 3 | Сравнить CSV и явное исправление с текущим read-only аудитом. |
| [#46](https://github.com/gxbriel-17/ParserPNGCitivAiRed/pull/46) | `master` → `feat/issue-18-collection-update` | SUCCESS | MERGEABLE / CLEAN | 3 | Альтернатива QML обновлению в #35. |
| [#47](https://github.com/gxbriel-17/ParserPNGCitivAiRed/pull/47) | `master` → `feat/issue-19-filter-preview` | SUCCESS | MERGEABLE / CLEAN | 3 | Альтернатива preview в #36. |
| [#48](https://github.com/gxbriel-17/ParserPNGCitivAiRed/pull/48) | `feat/qml-compact-russian-log` → `feat/civitai-tag-name-research` | SUCCESS | MERGEABLE / CLEAN | 18 | Сохранить QML-цепочку; повторно не сливать. |
| [#49](https://github.com/gxbriel-17/ParserPNGCitivAiRed/pull/49) | `master` → `feat/issue-21-adaptive-concurrency` | SUCCESS | MERGEABLE / CLEAN | 3 | Альтернатива cdn_concurrency в #37. |
| [#50](https://github.com/gxbriel-17/ParserPNGCitivAiRed/pull/50) | `master` → `feat/issue-22-presets` | SUCCESS | MERGEABLE / CLEAN | 3 | Альтернатива download_presets в #39. |
| [#51](https://github.com/gxbriel-17/ParserPNGCitivAiRed/pull/51) | `master` → `feat/issue-23-collection-ui` | SUCCESS | MERGEABLE / CLEAN | 3 | Альтернатива QML коллекциям в #40. |
| [#52](https://github.com/gxbriel-17/ParserPNGCitivAiRed/pull/52) | `master` → `feat/issue-24-decomposition` | SUCCESS | MERGEABLE / CLEAN | 4 | Выделение model_title и описание границ для оценки отдельно. |

## Порядок интеграции

1. Взять QML-цепочку #48 как основу, сохранить исправление конфликта файлов.
2. Проверить #9/#15/#20/#16 и совместимость состояния.
3. Проверить #14/#18, затем #17/#19.
4. Проверить #21/#22/#23 и #25.
5. Точечно завершить #24, затем сверить все обязательные пункты #11.
6. CI и Windows QA перед закрытием задач. Прямых коммитов в master нет.

Альтернативные PR оставлены открытыми до интеграции и проверки целевой ветки. Их закрытие требует подтверждения отсутствия уникальных нужных изменений.
