import QtQuick
import QtQuick.Layouts
import QtQuick.Controls.Basic
import ".."
import "../components"

ColumnLayout {
    id: page
    spacing: Theme.sp16

    RowLayout {
        Layout.fillWidth: true
        ColumnLayout {
            spacing: 2
            Text {
                text: "Пакетная загрузка"
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fontPageTitle
                font.weight: Font.DemiBold
                color: Theme.textPrimary
            }
            Text {
                text: "Добавьте список ссылок или найдите модели из папки загрузок. Дубликаты отсеиваются автоматически."
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fontCaption
                color: Theme.textSecondary
            }
        }
        Item { Layout.fillWidth: true }
        AppButton {
            text: "Из папки downloads"
            enabled: !controller.running
            onClicked: controller.discoverBatchFromOutput()
        }
    }

    AppCard {
        Layout.fillWidth: true
        RowLayout {
            Layout.fillWidth: true
            spacing: Theme.sp8
            TextArea {
                id: batchInput
                Layout.fillWidth: true
                Layout.preferredHeight: 68
                placeholderText: "Вставьте одну или несколько ссылок Civitai (через перенос строки, пробел или запятую)..."
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fontBody
                color: Theme.textPrimary
                placeholderTextColor: Theme.textSecondary
                wrapMode: TextEdit.Wrap
                selectByMouse: true
                background: Rectangle {
                    radius: Theme.r12
                    color: Theme.surfaceSecondary
                    border.width: batchInput.activeFocus ? 2 : 1
                    border.color: batchInput.activeFocus ? Theme.borderFocus : Theme.border
                }
            }
            ColumnLayout {
                spacing: Theme.sp8
                AppButton {
                    text: "Добавить"
                    onClicked: {
                        var res = controller.batchModel.addUrls(batchInput.text)
                        if (res.added > 0) batchInput.text = ""
                        toast.showToast("Добавлено: " + res.added + (res.duplicates > 0 ? " · дубликатов: " + res.duplicates : ""), res.added > 0 ? "success" : "warning")
                    }
                }
                AppButton {
                    text: "Из буфера"
                    onClicked: {
                        var clip = controller.clipboardText()
                        var res = controller.batchModel.addUrls(clip)
                        toast.showToast("Из буфера: +" + res.added + " (дубликатов: " + res.duplicates + ")", res.added > 0 ? "success" : "info")
                    }
                }
            }
        }

        RowLayout {
            Layout.fillWidth: true
            spacing: Theme.sp8
            AppButton {
                variant: "primary"
                text: "Запустить очередь"
                enabled: !controller.running && controller.batchModel.rowCount() > 0
                onClicked: controller.startBatch(false)
            }
            AppButton {
                text: "Повторить ошибки"
                enabled: !controller.running && controller.batchModel.rowCount() > 0
                onClicked: controller.startBatch(true)
            }
            Item { Layout.fillWidth: true }
            AppButton {
                variant: "danger"
                text: "Очистить список"
                enabled: !controller.running && controller.batchModel.rowCount() > 0
                onClicked: controller.batchModel.clear()
            }
        }
    }

    AppCard {
        Layout.fillWidth: true
        Layout.fillHeight: true

        ListView {
            id: queueList
            Layout.fillWidth: true
            Layout.fillHeight: true
            clip: true
            spacing: Theme.sp8
            model: controller.batchModel

            EmptyState {
                anchors.centerIn: parent
                visible: queueList.count === 0
                iconGlyph: "☰"
                title: "Очередь пуста"
                description: "Вставьте ссылки на модели выше или нажмите «Из папки downloads»."
            }

            delegate: Rectangle {
                width: queueList.width
                height: 54
                radius: Theme.r12
                color: Theme.surfaceSecondary
                border.width: 1
                border.color: status === "failed" ? Theme.danger : (status === "done" ? Theme.success : Theme.border)

                RowLayout {
                    anchors.fill: parent
                    anchors.leftMargin: Theme.sp12
                    anchors.rightMargin: Theme.sp8
                    spacing: Theme.sp12

                    Rectangle {
                        radius: Theme.r8
                        color: {
                            if (status === "done") return Theme.successSoft
                            if (status === "failed") return Theme.dangerSoft
                            if (status === "running") return Theme.accentSoft
                            return Theme.surface
                        }
                        implicitWidth: 88
                        implicitHeight: 26
                        Text {
                            anchors.centerIn: parent
                            text: status === "done" ? "Готово" : (status === "failed" ? "Ошибка" : (status === "running" ? "В работе" : "Ожидает"))
                            font.family: Theme.fontFamily
                            font.pixelSize: Theme.fontCaption
                            font.weight: Font.DemiBold
                            color: status === "done" ? Theme.success : (status === "failed" ? Theme.danger : (status === "running" ? Theme.accent : Theme.textSecondary))
                        }
                    }

                    ColumnLayout {
                        Layout.fillWidth: true
                        spacing: 2
                        Text {
                            text: title
                            font.family: Theme.fontFamily
                            font.pixelSize: Theme.fontBody
                            font.weight: Font.Medium
                            color: Theme.textPrimary
                            elide: Text.ElideRight
                            Layout.fillWidth: true
                        }
                        Text {
                            text: errorText.length > 0 ? errorText : (url + (filesCount > 0 ? "  ·  файлов: " + filesCount : ""))
                            font.family: Theme.fontFamily
                            font.pixelSize: Theme.fontCaption
                            color: errorText.length > 0 ? Theme.danger : Theme.textSecondary
                            elide: Text.ElideRight
                            Layout.fillWidth: true
                        }
                    }

                    AppButton {
                        variant: "ghost"
                        text: "✕"
                        enabled: !controller.running
                        onClicked: controller.batchModel.removeAt(index)
                    }
                }
            }
        }
    }
}
