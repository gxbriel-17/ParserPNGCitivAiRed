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
    width: 1440
    height: 900
    minimumWidth: 920
    minimumHeight: 620
    title: "Civitai Gallery Downloader"
    color: Theme.bg

    property int currentPage: 0
    property bool logExpanded: false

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
            compact: win.width < 1100
            currentIndex: win.currentPage
            items: [
                { label: "Загрузка", icon: "↓" },
                { label: "Пакетная загрузка", icon: "☰", badge: controller.batchModel.rowCount() > 0 ? String(controller.batchModel.rowCount()) : "" },
                { label: "Фильтры", icon: "▽" },
                { label: "ЧС промптов", icon: "⊘" },
                { label: "ЧС авторов", icon: "⊗" },
                { label: "История", icon: "◷" },
                { label: "Настройки", icon: "⚙" }
            ]
            onNavigate: index => win.currentPage = index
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
                            text: (sidebar.items && sidebar.items[win.currentPage]) ? sidebar.items[win.currentPage].label : ""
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
                        glyph: Theme.darkMode ? "☀" : "🌙"
                        tooltipText: Theme.darkMode ? "Светлая тема" : "Тёмная тема"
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
                    anchors.fill: parent
                    anchors.margins: Theme.sp24
                    currentIndex: win.currentPage

                    DownloadPage {
                        onOpenFilters: win.currentPage = 2
                        onOpenBatch: win.currentPage = 1
                    }
                    BatchPage { }
                    FiltersPage {
                        onOpenPromptBlacklist: win.currentPage = 3
                        onOpenAuthorBlacklist: win.currentPage = 4
                    }
                    PromptBlacklistPage { }
                    AuthorBlacklistPage { }
                    HistoryPage { }
                    SettingsPage { }
                }
            }

            // Persistent Bottom Bar + Collapsible Log Drawer
            Rectangle {
                Layout.fillWidth: true
                color: Theme.chromeBg
                border.width: 1
                border.color: Theme.border
                implicitHeight: bottomCol.implicitHeight + Theme.sp16

                ColumnLayout {
                    id: bottomCol
                    anchors.fill: parent
                    anchors.margins: Theme.sp12
                    anchors.leftMargin: Theme.sp24
                    anchors.rightMargin: Theme.sp24
                    spacing: Theme.sp8

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: Theme.sp12

                        AppProgressBar {
                            Layout.fillWidth: true
                            from: 0
                            to: controller.progressMax
                            value: controller.progressValue
                            indeterminate: controller.progressIndeterminate
                        }

                        Text {
                            text: "Скачано: " + controller.downloadedCount + "  ·  Пропущено: " + controller.skippedCount + (controller.errorCount > 0 ? "  ·  Ошибок: " + controller.errorCount : "") + (controller.etaText.length > 0 ? "  ·  Осталось: " + controller.etaText : "")
                            font.family: Theme.fontFamily
                            font.pixelSize: Theme.fontCaption
                            font.weight: Font.Medium
                            color: Theme.textSecondary
                        }

                        AppButton {
                            variant: "danger"
                            text: "Остановить"
                            visible: controller.running
                            onClicked: controller.stopProcess()
                        }

                        AppButton {
                            variant: "ghost"
                            text: win.logExpanded ? "Скрыть журнал ▾" : "Журнал ▴"
                            onClicked: win.logExpanded = !win.logExpanded
                        }
                    }

                    RowLayout {
                        Layout.fillWidth: true
                        Text {
                            text: controller.statusText
                            font.family: Theme.fontFamily
                            font.pixelSize: Theme.fontCaption
                            color: Theme.textSecondary
                            Layout.fillWidth: true
                            elide: Text.ElideRight
                        }
                    }

                    // Collapsible Log Drawer
                    ColumnLayout {
                        Layout.fillWidth: true
                        visible: win.logExpanded
                        spacing: Theme.sp8

                        RowLayout {
                            Layout.fillWidth: true
                            spacing: Theme.sp8
                            AppTextField {
                                Layout.preferredWidth: 240
                                placeholderText: "Поиск в журнале…"
                                onTextEdited: controller.logModel.setSearch(text)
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
                            Layout.preferredHeight: 170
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
                                onCountChanged: Qt.callLater(positionViewAtEnd)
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
}
