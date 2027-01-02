"""Capture a QML window using isolated settings for design review."""
import argparse
import os
import sys
import tempfile
from pathlib import Path

parser = argparse.ArgumentParser()
parser.add_argument("--output", default="target/qml-preview.png")
parser.add_argument("--page", type=int, default=2, choices=range(8))
parser.add_argument("--width", type=int, default=1440)
parser.add_argument("--height", type=int, default=900)
parser.add_argument("--dark", action="store_true")
parser.add_argument("--tag-mode", action="store_true", help="Preview tag download mode")
parser.add_argument("--open-filters", action="store_true")
parser.add_argument("--open-log", action="store_true")
parser.add_argument("--hover", nargs=2, type=int, metavar=("X", "Y"), help="Move the pointer to a window coordinate before capture")
parser.add_argument("--demo-collections", action="store_true")
parser.add_argument("--demo-progress", action="store_true", help="Show simulated carousel progress without downloading")
args = parser.parse_args()
os.environ.setdefault("QT_QUICK_BACKEND", "software")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PySide6.QtCore import QCoreApplication, QEvent, QTimer
from PySide6.QtWidgets import QApplication

from app_qml import create_engine
from ui_qml.controller import AppController

with tempfile.TemporaryDirectory(prefix="qml-preview-") as temp:
    app = QApplication([])
    controller = AppController(settings_path=Path(temp) / "settings.json")
    controller.darkMode = args.dark
    controller.outputDir = "C:/Gallery"
    controller.gender = "Только девушки"
    controller.orientation = "Портрет"
    engine, _ = create_engine(controller)
    if not engine.rootObjects():
        raise SystemExit("QML failed to load")
    window = engine.rootObjects()[0]
    window.setWidth(args.width)
    window.setHeight(args.height)
    window.setProperty("currentPage", args.page)
    if args.tag_mode:
        from PySide6.QtCore import QObject
        page = window.findChild(QObject, "downloadPage")
        page.setProperty("tagMode", True)
        controller.globalTags = "4, 66"
    if args.open_log:
        window.setProperty("logExpanded", True)
        controller._handle_line("2027-01-02 12:00:00,001 - INFO - Scanning combined gallery for model 7240")
        controller._handle_line("2027-01-02 12:00:01,001 - INFO - API page batch result: downloaded=12, skipped=4, scheduled=12")
        controller._handle_line('GUI_EVENT {"type":"file-detail","image_id":"12345","post_id":812,"path":"C:/Gallery/12345.png"}')
        controller._handle_line('GUI_EVENT {"type":"file-detail","image_id":"12346","post_id":812,"path":"C:/Gallery/12346.png","carousel_extra":true}')
    if args.demo_progress:
        controller._reset_run_metrics("Загрузка галереи", "Проверка выбранных публикаций", True, 500)
        controller._handle_line('GUI_EVENT {"type":"page-progress","page":4,"downloaded":172,"skipped":31,"api_items":203}')
        controller._handle_line('GUI_EVENT {"type":"stage-progress","stage":"carousels","done":18,"total":42,"files_per_second":2.4}')
    if args.open_filters:
        from PySide6.QtCore import QMetaObject, QObject
        dialog = window.findChild(QObject, "quickFiltersDialog")
        if dialog is None:
            raise SystemExit("Quick filters dialog not found")
        QTimer.singleShot(300, lambda: QMetaObject.invokeMethod(dialog, "open"))

    if args.hover:
        from PySide6.QtCore import QPoint
        from PySide6.QtTest import QTest
        QTimer.singleShot(300, lambda: QTest.mouseMove(window, QPoint(*args.hover)))

    if args.demo_collections:
        def demo_collections():
            controller._collections = [
                {"name": "Illustration [123]", "count": 820, "bytes": 856000000, "latest": 1798761600,
                 "state": "Есть изображения", "url": "https://civitai.com/models/123", "path": "C:/Gallery/Example"},
                {"name": "Portraits [456]", "count": 215, "bytes": 312000000, "latest": 1798675200,
                 "state": "Есть изображения", "url": "https://civitai.com/models/456", "path": "C:/Gallery/Portraits"},
            ]
            controller.collectionsChanged.emit()
        QTimer.singleShot(300, demo_collections)

    def capture():
        out = Path(args.output)
        out.parent.mkdir(parents=True, exist_ok=True)
        if not window.grabWindow().save(str(out)):
            raise RuntimeError("Window capture failed")
        print(out.resolve(), flush=True)
        window.close()
        app.quit()

    QTimer.singleShot(1600 if args.hover else 900, capture)
    app.exec()
    engine.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
