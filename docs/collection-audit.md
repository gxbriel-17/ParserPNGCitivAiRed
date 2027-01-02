# Collection audit

Use “Проверить коллекцию” in QML to inspect the selected output directory.
The worker decodes images, hashes duplicates, checks recovery and tracking
SQLite indexes, and reports temporary files and missing metadata. It reports
possible incomplete posts using locally known metadata only. API verification
is needed to determine whether every frame is actually expected.

The JSON report is written under the application settings directory in
`audit-reports`. Collection files are never deleted or modified by audit.
The separate “Восстановить карусели” action uses the existing recovery worker
to fetch missing carousel frames. Corrupt images and legacy metadata require
further repair support. Review duplicate findings manually.

CLI: `python tools/audit_collection.py <collection> --report <outside-path>`.
An optional `--tracking` argument checks a tracking database read-only.
