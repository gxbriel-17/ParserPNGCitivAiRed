"""Entry point for the PySide6 + Qt Quick (QML) desktop application."""
from __future__ import annotations

import os
import sys
from pathlib import Path

from PySide6.QtCore import QUrl
from PySide6.QtGui import QIcon
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtQuickControls2 import QQuickStyle
from PySide6.QtWidgets import QApplication

from ui_qml.controller import AppController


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
    raise SystemExit(main())
