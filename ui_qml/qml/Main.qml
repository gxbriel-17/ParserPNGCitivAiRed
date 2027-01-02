import QtQuick
import QtQuick.Window
import QtQuick.Layouts
import QtQuick.Controls.Basic
import "."
import "components"
import "pages"

ApplicationWindow {
    id: win
    visible: true
    width: 1180
    height: 800
    minimumWidth: 920
    minimumHeight: 620
    title: "Civitai Gallery Downloader"
    color: Theme.bg

    property int currentPage: 0
    property bool logExpanded: false
    property real logHeight: Math.min(360, Math.max(220, height * 0.38))
    readonly property real contentMaxWidth: 1080

    // Global Keyboard Shortcuts
    Shortcut { sequence: "Ctrl+1"; onActivated: win.currentPage = 0 }
    Shortcut { sequence: "Ctrl+2"; onActivated: win.currentPage = 1 }
    Shortcut { sequence: "Ctrl+3"; onActivated: win.currentPage = 7 }
    Shortcut { sequence: "Ctrl+4"; onActivated: win.currentPage = 3 }
    Shortcut { sequence: "Ctrl+5"; onActivated: win.currentPage = 4 }
    Shortcut { sequence: "Ctrl+6"; onActivated: win.currentPage = 5 }
    Shortcut { sequence: "Ctrl+7"; onActivated: win.currentPage = 6 }
    Shortcut {
        sequence: "Ctrl+L"
        onActivated: {
            win.currentPage = 0
            downloadPage.focusUrlField()
        }
    }
    Shortcut {
        sequence: "Ctrl+Shift+V"
        onActivated: {
            win.currentPage = 0
            downloadPage.focusUrlField()
            controller.pasteUrlFromClipboard()
            toast.showToast("Ссылка вставлена из буфера", "info")
        }
    }
    Shortcut {
        sequence: "Ctrl+Return"
        onActivated: {
            if (controller.running || shortcutDialog.opened || downloadPage.quickFiltersOpen() || batchPage.quickFiltersOpen()) return
            if (win.currentPage === 1 && controller.batchModel.rowCount() > 0)
                controller.startBatch(false)
            else if (win.currentPage === 0)
                downloadPage.startCurrentDownload()
        }
    }
    Shortcut {
        sequence: "Ctrl+S"
        onActivated: {
            if (controller.saveSettings())
                toast.showToast("Настройки сохранены", "success")
        }
    }
    Shortcut {
        sequence: "Ctrl+Shift+F"
        enabled: !shortcutDialog.opened && !downloadPage.quickFiltersOpen() && !batchPage.quickFiltersOpen() && (win.currentPage === 0 || win.currentPage === 1)
        onActivated: {
            if (win.currentPage === 0) downloadPage.showQuickFilters()
            else batchPage.showQuickFilters()
        }
    }
    Shortcut {
        sequence: "Ctrl+Shift+Return"
        enabled: controller.running
        onActivated: controller.stopProcess()
    }
    Shortcut {
        sequence: "Ctrl+Shift+O"
        onActivated: {
            if (win.currentPage === 1) controller.openBatchOutputFolder()
            else controller.openOutputFolder()
        }
    }
    Shortcut { sequence: "Ctrl+J"; onActivated: win.logExpanded = !win.logExpanded }
    Shortcut {
        sequence: "Ctrl+F"
        onActivated: {
            win.logExpanded = true
            logSearchField.forceActiveFocus()
            logSearchField.selectAll()
        }
    }
    Shortcut { sequence: "Ctrl+T"; onActivated: controller.darkMode = !controller.darkMode }
    Shortcut { sequence: "F1"; onActivated: shortcutDialog.open() }
    Shortcut {
        sequence: "Escape"
        onActivated: {
            if (shortcutDialog.opened) shortcutDialog.close()
            else if (win.logExpanded) win.logExpanded = false
        }
    }

    Component.onCompleted: {
        Theme.darkMode = controller.darkMode
        Theme.animationsEnabled = controller.animationsEnabled
    }

    onClosing: {
        controller.saveSettings()
        controller.saveWindowGeometry(win.width + "x" + win.height)
    }

    Connections {
        target: controller
        function onSettingsChanged() {
            Theme.darkMode = controller.darkMode
            Theme.animationsEnabled = controller.animationsEnabled
        }
        function onToastRequested(msg, level) {
            toast.showToast(msg, level)
        }
    }

    RowLayout {
        anchors.fill: parent
        spacing: 0

        // Left Navigation Sidebar
        AppSidebar {
            id: sidebar
            Layout.fillHeight: true
            compact: win.width < 1000
            currentIndex: [0, 1, 7, 6].indexOf(win.currentPage) >= 0 ? [0, 1, 7, 6].indexOf(win.currentPage) : 3
            items: [
                { label: "Скачивание", icon: "↓", shortcut: "Ctrl+1" },
                { label: "Очередь", icon: "☰", shortcut: "Ctrl+2", badge: controller.batchModel.rowCount() > 0 ? String(controller.batchModel.rowCount()) : "" },
                { label: "Коллекции", icon: "▤", shortcut: "Ctrl+3" },
                { label: "Настройки", icon: "⚙", shortcut: "Ctrl+7" }
            ]
            onNavigate: index => win.currentPage = [0, 1, 7, 6][index]
        }

        // Main Workspace + Top Header + Persistent Bottom Bar
        ColumnLayout {
            Layout.fillWidth: true
            Layout.fillHeight: true
            spacing: 0

            // Top Header Bar
            Rectangle {
                Layout.fillWidth: true
                implicitHeight: 54
                color: Theme.chromeBg
                border.width: 1
                border.color: Theme.border

                RowLayout {
                    anchors.fill: parent
                    anchors.leftMargin: Theme.sp24
                    anchors.rightMargin: Theme.sp24
                    spacing: Theme.sp12

                    RowLayout {
                        spacing: Theme.sp8
                        Text {
                            text: "Рабочее пространство"
                            font.family: Theme.fontFamily
                            font.pixelSize: Theme.fontBody
                            color: Theme.textSecondary
                        }
                        Text {
                            text: "›"
                            font.family: Theme.fontFamily
                            font.pixelSize: Theme.fontBody
                            color: Theme.textSecondary
                        }
                        Text {
                            text: ["Скачивание", "Очередь", "Фильтры", "ЧС промптов", "ЧС авторов", "История", "Настройки", "Коллекции"][win.currentPage] || ""
                            font.family: Theme.fontFamily
                            font.pixelSize: Theme.fontCardTitle
                            font.weight: Font.DemiBold
                            color: Theme.textPrimary
                        }
                    }

                    Item { Layout.fillWidth: true }

                    // Current Operation Pill
                    Rectangle {
                        radius: Theme.r8
                        color: controller.running ? Theme.accentSoft : Theme.surfaceSecondary
                        implicitWidth: opText.implicitWidth + Theme.sp16
                        implicitHeight: 28
                        Text {
                            id: opText
                            anchors.centerIn: parent
                            text: controller.currentOperation
                            font.family: Theme.fontFamily
                            font.pixelSize: Theme.fontCaption
                            font.weight: Font.Medium
                            color: controller.running ? Theme.accent : Theme.textSecondary
                        }
                    }

                    // API Status Pill
                    Rectangle {
                        radius: Theme.r8
                        color: controller.hasApiKey ? Theme.successSoft : Theme.surfaceSecondary
                        implicitWidth: apiText.implicitWidth + Theme.sp16
                        implicitHeight: 28
                        Text {
                            id: apiText
                            anchors.centerIn: parent
                            text: controller.hasApiKey ? "API: ключ задан" : "API: публичный режим"
                            font.family: Theme.fontFamily
                            font.pixelSize: Theme.fontCaption
                            font.weight: Font.Medium
                            color: controller.hasApiKey ? Theme.success : Theme.textSecondary
                        }
                    }

                    IconButton {
                        glyph: "?"
                        tooltipText: "Горячие клавиши (F1)"
                        onClicked: shortcutDialog.open()
                    }

                    IconButton {
                        glyph: Theme.darkMode ? "☼" : "☾"
                        tooltipText: (Theme.darkMode ? "Светлая тема" : "Тёмная тема") + " (Ctrl+T)"
                        onClicked: controller.darkMode = !controller.darkMode
                    }
                }
            }

            // Central Page Area
            Item {
                Layout.fillWidth: true
                Layout.fillHeight: true

                StackLayout {
                    id: pageStack
                    anchors.horizontalCenter: parent.horizontalCenter
                    anchors.top: parent.top
                    anchors.bottom: parent.bottom
                    anchors.topMargin: Theme.sp16
                    anchors.bottomMargin: Theme.sp16
                    width: Math.min(win.contentMaxWidth, Math.max(0, parent.width - 2 * Theme.sp16))
                    currentIndex: win.currentPage

                    DownloadPage {
                        id: downloadPage
                        onOpenFilters: win.currentPage = 2
                        onOpenBatch: win.currentPage = 1
                    }
                    BatchPage { id: batchPage }
                    FiltersPage {
                        onOpenPromptBlacklist: win.currentPage = 3
                        onOpenAuthorBlacklist: win.currentPage = 4
                    }
                    PromptBlacklistPage { }
                    AuthorBlacklistPage { }
                    HistoryPage { }
                    SettingsPage {
                        onOpenSection: index => win.currentPage = index
                    }
                    CollectionsPage { }
                }
            }

            // Persistent Bottom Bar + Collapsible Log Drawer
            Rectangle {
                Layout.fillWidth: true
                color: Theme.chromeBg
                border.width: 1
                border.color: Theme.border
                implicitHeight: bottomCol.implicitHeight

                ColumnLayout {
                    id: bottomCol
                    anchors.fill: parent
                    anchors.margins: 0
                    spacing: Theme.sp8

                    RunStatusPanel {
                        logExpanded: win.logExpanded
                        onToggleLog: win.logExpanded = !win.logExpanded
                    }

                    // Collapsible Log Drawer
                    ColumnLayout {
                        Layout.fillWidth: true
                        Layout.leftMargin: Math.max(Theme.sp16, (win.width - sidebar.width - win.contentMaxWidth) / 2)
                        Layout.rightMargin: Math.max(Theme.sp16, (win.width - sidebar.width - win.contentMaxWidth) / 2)
                        Layout.bottomMargin: Theme.sp12
                        visible: win.logExpanded
                        spacing: Theme.sp8

                        Rectangle {
                            Layout.fillWidth: true
                            implicitHeight: 12
                            color: "transparent"
                            Rectangle {
                                anchors.centerIn: parent
                                width: 42; height: 3; radius: 2
                                color: dragHandle.containsMouse ? Theme.accent : Theme.border
                            }
                            MouseArea {
                                id: dragHandle
                                anchors.fill: parent
                                hoverEnabled: true
                                cursorShape: Qt.SizeVerCursor
                                AppTooltip {
                                    visible: dragHandle.containsMouse
                                    text: "Потяните вверх или вниз, чтобы изменить высоту журнала"
                                }
                                property real startY: 0
                                property real startHeight: 0
                                onPressed: mouse => {
                                    startY = mapToItem(win.contentItem, mouse.x, mouse.y).y
                                    startHeight = win.logHeight
                                }
                                onPositionChanged: mouse => {
                                    if (pressed) {
                                        let y = mapToItem(win.contentItem, mouse.x, mouse.y).y
                                        win.logHeight = Math.max(160, Math.min(win.height * 0.58, startHeight + startY - y))
                                    }
                                }
                            }
                        }

                        RowLayout {
                            Layout.fillWidth: true
                            spacing: Theme.sp8
                            AppTextField {
                                id: logSearchField
                                Layout.preferredWidth: 240
                                placeholderText: "Поиск в журнале… (Ctrl+F)"
                                onTextEdited: controller.logModel.setSearch(text)
                            }
                            AppCheckBox {
                                text: "Оригинал"
                                tooltipText: "Показать исходные сообщения загрузчика."
                                onToggled: controller.logModel.setOriginal(checked)
                            }
                            AppCheckBox {
                                id: followLog
                                text: "Следить"
                                checked: true
                            }
                            AppCheckBox {
                                text: "Только ошибки и пропуски"
                                onToggled: controller.logModel.setErrorsOnly(checked)
                            }
                            Item { Layout.fillWidth: true }
                            AppButton { text: "Очистить"; onClicked: controller.logModel.clear() }
                            AppButton { text: "Экспорт…"; onClicked: controller.exportLogDialog() }
                        }

                        Rectangle {
                            Layout.fillWidth: true
                            Layout.preferredHeight: Math.min(win.logHeight, win.height * 0.58)
                            Layout.minimumHeight: 120
                            radius: Theme.r12
                            color: Theme.bg
                            border.width: 1
                            border.color: Theme.border

                            ListView {
                                id: logView
                                anchors.fill: parent
                                anchors.margins: Theme.sp8
                                clip: true
                                model: controller.logModel
                                onCountChanged: if (followLog.checked) Qt.callLater(positionViewAtEnd)
                                ScrollBar.vertical: ScrollBar { }
                                delegate: Text {
                                    width: logView.width - 12
                                    text: model.text
                                    font.family: Theme.monoFamily
                                    font.pixelSize: 12
                                    wrapMode: Text.WrapAnywhere
                                    color: {
                                        if (model.level === "error") return Theme.danger
                                        if (model.level === "skip") return Theme.warning
                                        if (model.level === "ok") return Theme.success
                                        return Theme.textPrimary
                                    }
                                }
                            }
                        }
                    }
                }
            }
        }
    }

    AppToast {
        id: toast
        anchors.horizontalCenter: parent.horizontalCenter
        anchors.bottom: parent.bottom
        anchors.bottomMargin: 84
        z: 100
    }

    AppDialog {
        id: shortcutDialog
        heading: "Горячие клавиши"
        subtitle: "Быстрая навигация и управление без мыши"
        width: 480
        standardButtons: Dialog.Close

        contentItem: ColumnLayout {
            spacing: Theme.sp8
            Repeater {
                model: [
                    { keys: "Ctrl + 1 … 7", desc: "Переключение разделов боковой панели" },
                    { keys: "Ctrl + L", desc: "Перейти к полю URL модели" },
                    { keys: "Ctrl + Shift + V", desc: "Вставить ссылку из буфера обмена" },
                    { keys: "Ctrl + Enter", desc: "Начать загрузку / запустить пакет" },
                    { keys: "Ctrl + Shift + Enter", desc: "Остановить текущую загрузку" },
                    { keys: "Ctrl + Shift + F", desc: "Настроить фильтры изображений" },
                    { keys: "Ctrl + Shift + O", desc: "Открыть папку сохранения" },
                    { keys: "Ctrl + S", desc: "Сохранить настройки" },
                    { keys: "Ctrl + J", desc: "Открыть или скрыть журнал событий" },
                    { keys: "Ctrl + F", desc: "Поиск по журналу событий" },
                    { keys: "Ctrl + T", desc: "Переключить светлую / тёмную тему" },
                    { keys: "F1 / Esc", desc: "Открыть справку / закрыть окно или журнал" }
                ]
                delegate: RowLayout {
                    Layout.fillWidth: true
                    spacing: Theme.sp12
                    Rectangle {
                        radius: Theme.r8
                        color: Theme.surfaceSecondary
                        border.width: 1
                        border.color: Theme.border
                        implicitWidth: 140
                        implicitHeight: 28
                        Text {
                            anchors.centerIn: parent
                            text: modelData.keys
                            font.family: Theme.monoFamily
                            font.pixelSize: 12
                            font.weight: Font.DemiBold
                            color: Theme.textPrimary
                        }
                    }
                    Text {
                        text: modelData.desc
                        font.family: Theme.fontFamily
                        font.pixelSize: Theme.fontBody
                        color: Theme.textPrimary
                        Layout.fillWidth: true
                    }
                }
            }
        }
    }
}
