"""Entry point for the PySide6 + Qt Quick (QML) desktop application."""
from __future__ import annotations

import os
import sys
from pathlib import Path

if "__compiled__" in globals():
    sys._parser_compiled = True

from PySide6.QtCore import QUrl
from PySide6.QtGui import QIcon
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtQuickControls2 import QQuickStyle
from PySide6.QtWidgets import QApplication

from ui_qml.controller import AppController


def dispatch_worker(argv):
    """Run a packaged worker in a separate process of the same executable."""
    import importlib
    modules = {
        "download": "CivitAI_Image_grabber_upstream.civit_image_downloader",
        "zip": "zip_downloads",
        "audit": "tools.audit_collection",
    }
    if len(argv) < 3 or argv[2] not in modules:
        raise SystemExit("Unknown worker")
    worker = argv[2]
    if "__compiled__" in globals():
        from core.runtime_paths import standalone_data_dir
        data_dir = standalone_data_dir()
        data_dir.mkdir(parents=True, exist_ok=True)
        os.environ.setdefault("CIVITAI_LOG_FILE", str(data_dir / "downloader.log"))
        os.environ.setdefault("CIVITAI_TRACKING_DATABASE", str(data_dir / "tracking_database.sqlite"))
    sys.argv = [argv[0], *argv[3:]]
    return importlib.import_module(modules[worker]).main()


def create_engine(controller: AppController | None = None) -> tuple[QQmlApplicationEngine, AppController]:
    QQuickStyle.setStyle("Basic")
    ctrl = controller or AppController()
    engine = QQmlApplicationEngine()
    engine.rootContext().setContextProperty("controller", ctrl)
    qml_path = Path(__file__).resolve().parent / "ui_qml" / "qml" / "Main.qml"
    engine.load(QUrl.fromLocalFile(str(qml_path)))
    return engine, ctrl


def main() -> int:
    os.environ.setdefault("QT_ENABLE_HIGHDPI_SCALING", "1")
    app = QApplication(sys.argv)
    app.setApplicationName("Civitai Gallery Downloader")
    app.setOrganizationName("ParserPNGCitivAiRed")
    icon_path = Path(__file__).resolve().parent / "icon.ico"
    if icon_path.is_file():
        app.setWindowIcon(QIcon(str(icon_path)))

    engine, _ctrl = create_engine()
    if not engine.rootObjects():
        return 1
    app.aboutToQuit.connect(_ctrl.saveSettings)
    return app.exec()


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--worker":
        raise SystemExit(dispatch_worker(sys.argv))
    raise SystemExit(main())
