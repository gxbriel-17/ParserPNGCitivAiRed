"""Russian presentation of common downloader messages. Raw logs remain available."""
import re

_PATTERNS = [
    (r"^Starting Civitai Downloader run.*$", "Запуск загрузчика Civitai"),
    (r"^Output Directory: (.*)$", r"Папка сохранения: \1"),
    (r"^Semaphore Limit: (.*)$", r"Параллельные загрузки: \1"),
    (r"^Scanning combined gallery for model (.*)$", r"Проверка общей галереи модели \1"),
    (r"^Checking (\d+) selected posts for remaining carousel frames\.$", r"Проверка оставшихся кадров в \1 выбранных постах."),
    (r"^Carousel check finished: (\d+) posts, (\d+) image metadata records inspected\.$", r"Проверка каруселей завершена · постов \1 · записей \2"),
    (r"^Local post audit: (.*)$", r"Проверка локальных постов: \1"),
    (r"^Scheduled (\d+) image downloads from this API page\.$", r"Запланировано загрузок с этой страницы: \1"),
    (r"^API page batch result: downloaded=(\d+), skipped=(\d+), scheduled=(\d+)$", r"Страница API · скачано \1 · пропущено \2 · запланировано \3"),
    (r"^Some downloads failed; the gallery checkpoint was retained for retry\.$", "Часть загрузок не удалась. Точка продолжения сохранена."),
    (r"^Resuming gallery from saved cursor \((.*) cached records\)$", r"Продолжение галереи · сохранённых записей \1"),
    (r"^Scanning (\d+) selected posts(.*)$", r"Проверка \1 выбранных постов\2"),
    (r"^Version (\d+)/(\d+): (.*)$", r"Версия \1 из \2 · \3"),
    (r"^Global image limit \((\d+)\).*", r"Достигнут лимит изображений: \1"),
    (r"^Run finished successfully\.$", "Операция успешно завершена."),
    (r"^Run finished with errors\.$", "Операция завершена с ошибками."),
    (r"^Total run duration: (.*) seconds$", r"Общее время: \1 с"),
    (r"^HTTP error DL (.*)$", r"Ошибка HTTP при загрузке: \1"),
    (r"^Network error DL (.*)$", r"Ошибка сети при загрузке: \1"),
    (r"^FS error DL/write (.*)$", r"Ошибка записи файла: \1"),
    (r"^Could not inspect carousel post (.*)$", r"Не удалось проверить пост карусели: \1"),
    (r"^Some posts could not be verified completely; checkpoint retained for retry\.$", "Не все посты проверены. Точка продолжения сохранена."),
    (r"^Gallery download failed; organizing files completed before the failure\.$", "Загрузка прервана. Раскладываем уже скачанные файлы."),
    (r"^Carousel completion interrupted; organizing completed files\.$", "Докачка каруселей прервана. Раскладываем готовые файлы."),
    (r"^HTTP Client closed\.$", "HTTP-соединение закрыто."),
    (r"^Database connection closed\.$", "Соединение с базой данных закрыто."),
    (r"^--- Starting Run Finalization ---$", "Завершение операции"),
    (r"^Run finalization steps\.\.\.$", "Завершение операции"),
    (r"^Scanning (.*)$", r"Сканирование: \1"),
]


def localize_log(line):
    # Keep timestamps and technical identifiers intact.
    match = re.match(r"^(\d{4}-\d\d-\d\d .*? - )(INFO|WARNING|ERROR|CRITICAL|DEBUG)( - )(.*)$", line)
    prefix = ""
    message = line
    if match:
        labels = {"INFO": "ИНФО", "WARNING": "ПРЕДУПРЕЖДЕНИЕ", "ERROR": "ОШИБКА",
                  "CRITICAL": "КРИТИЧЕСКАЯ ОШИБКА", "DEBUG": "ОТЛАДКА"}
        prefix = match[1] + labels[match[2]] + match[3]
        message = match[4]
    for pattern, replacement in _PATTERNS:
        if re.search(pattern, message):
            return prefix + re.sub(pattern, replacement, message, count=1)
    return prefix + message
