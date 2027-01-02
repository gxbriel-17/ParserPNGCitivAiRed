import QtQuick
import QtQuick.Layouts
import QtQuick.Controls.Basic
import ".."
import "../components"

ScrollView {
    id: page
    function showQuickFilters() { quickFilters.openFilters() }
    function quickFiltersOpen() { return quickFilters.isOpen() }
    clip: true
    contentWidth: availableWidth

    ColumnLayout {
        width: page.availableWidth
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
                text: "1) Выберите папку назначения  ·  2) Добавьте ссылки (или просканируйте папку)  ·  3) Нажмите «Запустить пакет»."
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fontCaption
                color: Theme.textSecondary
            }
        }
        Item { Layout.fillWidth: true }
        AppButton {
            variant: "primary"
            large: true
            text: "▶ Запустить пакет (" + queueList.count + ")"
            tooltipText: "Запустить очередь с текущими фильтрами и папкой назначения."
            shortcutHint: "Ctrl + Enter"
            enabled: !controller.running && queueList.count > 0 && controller.batchOutputDir.trim().length > 0
            onClicked: controller.startBatch(false)
        }
    }

    QuickFilters { id: quickFilters; Layout.fillWidth: true }

    AppCard {
        Layout.fillWidth: true
        Text { text: "Порядок версий для пакета"; color: Theme.textSecondary; font.family: Theme.fontFamily }
        AppComboBox {
            Layout.fillWidth: true
            model: ["Общая галерея", "Равномерно по версиям", "Сначала новые версии"]
            currentIndex: Math.max(0, model.indexOf(controller.versionDistribution))
            onActivated: controller.versionDistribution = currentText
        }
        Text { text: "Выбор применяется также к одиночной загрузке."; color: Theme.textSecondary; font.family: Theme.fontFamily }
    }

    // Step 1: Folders & Links
    AppCard {
        Layout.fillWidth: true

        SectionHeader {
            title: "Шаг 1 · Папки и добавление моделей"
        }

        GridLayout {
            Layout.fillWidth: true
            columns: page.width >= 960 ? 2 : 1
            columnSpacing: Theme.sp16
            rowSpacing: Theme.sp8

            ColumnLayout {
                Layout.fillWidth: true
                spacing: Theme.sp4
                Text { text: "Папка назначения пакета (куда сохранять)"; font.family: Theme.fontFamily; font.pixelSize: Theme.fontCaption; color: Theme.textSecondary }
                RowLayout {
                    Layout.fillWidth: true
                    spacing: Theme.sp8
                    AppTextField {
                        Layout.fillWidth: true
                        tooltipText: "Сюда будут сохранены изображения пакетной загрузки."
                        text: controller.batchOutputDir
                        onTextEdited: controller.setBatchOutputDir(text)
                    }
                    AppButton { text: "Обзор…"; onClicked: controller.browseBatchFolder() }
                    AppButton { text: "Открыть"; onClicked: controller.openBatchOutputFolder() }
                }
            }

            ColumnLayout {
                Layout.fillWidth: true
                spacing: Theme.sp4
                Text { text: "Поиск существующих моделей из папки"; font.family: Theme.fontFamily; font.pixelSize: Theme.fontCaption; color: Theme.textSecondary }
                RowLayout {
                    Layout.fillWidth: true
                    spacing: Theme.sp8
                    AppTextField {
                        Layout.fillWidth: true
                        tooltipText: "Папка для поиска уже известных моделей. Файлы отсюда не перемещаются."
                        readOnly: true
                        text: controller.batchSourceDir
                    }
                    AppButton { text: "Папка…"; enabled: !controller.running; onClicked: controller.browseBatchSourceFolder() }
                    AppButton { text: "Найти модели"; tooltipText: "Просканировать выбранную папку и добавить найденные модели в очередь."; enabled: !controller.running; onClicked: controller.discoverBatchFromOutput() }
                }
            }
        }

        StorageInfo { folder: controller.batchOutputDir }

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
                    border.color: batchInput.activeFocus ? Theme.borderFocus : Theme.inputBorder
                }
            }
            ColumnLayout {
                spacing: Theme.sp8
                AppButton {
                    variant: "primary"
                    text: "Добавить ссылки"
                    enabled: batchInput.text.trim().length > 0
                    onClicked: {
                        var res = controller.batchModel.addUrls(batchInput.text)
                        if (res.added > 0) batchInput.text = ""
                        toast.showToast("Добавлено: " + res.added + (res.duplicates > 0 ? " · дубликатов: " + res.duplicates : ""), res.added > 0 ? "success" : "warning")
                    }
                }
                AppButton {
                    text: "Вставить из буфера"
                    onClicked: {
                        var clip = controller.clipboardText()
                        var res = controller.batchModel.addUrls(clip)
                        toast.showToast("Из буфера: +" + res.added + " (дубликатов: " + res.duplicates + ")", res.added > 0 ? "success" : "info")
                    }
                }
            }
        }
    }

    // Step 2: Queue
    AppCard {
        Layout.fillWidth: true
        Layout.minimumHeight: 280
        Layout.preferredHeight: 380

        RowLayout {
            Layout.fillWidth: true
            spacing: Theme.sp8
            SectionHeader {
                title: "Шаг 2 · Очередь загрузки (" + queueList.count + ")"
            }
            Item { Layout.fillWidth: true }
            Text {
                text: controller.batchStorageStatus
                color: controller.batchStorageStatus.startsWith("Список") ? Theme.textSecondary : Theme.danger
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fontCaption
            }
            AppButton {
                text: "Обновить все"
                tooltipText: "Повторно проверить все модели очереди и скачать отсутствующие изображения."
                enabled: !controller.running && queueList.count > 0
                onClicked: controller.updateBatch()
            }
            AppButton {
                text: "Повторить ошибки"
                enabled: !controller.running && queueList.count > 0
                onClicked: controller.startBatch(true)
            }
            AppButton {
                variant: "danger"
                text: "Очистить список"
                enabled: !controller.running && queueList.count > 0
                onClicked: controller.batchModel.clear()
            }
        }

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
                description: "Вставьте ссылки на модели выше или нажмите «Найти модели» для сканирования папки."
            }

            delegate: Rectangle {
                id: batchRowCard
                width: queueList.width
                height: 54
                radius: Theme.r12
                color: rowHover.hovered ? Theme.surfaceHover : Theme.surfaceSecondary
                border.width: 1
                border.color: status === "failed" ? Theme.danger : (status === "done" ? Theme.success : (rowHover.hovered ? Theme.borderHover : Theme.border))
                Behavior on color { ColorAnimation { duration: Theme.animFast } }
                Behavior on border.color { ColorAnimation { duration: Theme.animFast } }
                HoverHandler { id: rowHover }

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
}
