import QtQuick
import QtQuick.Layouts
import QtQuick.Controls.Basic
import ".."
import "../components"

ColumnLayout {
    id: page
    property bool advancedOpen: false
    property bool showApiKey: false
    signal openFilters()
    signal openBatch()

    spacing: Theme.sp12

    ScrollView {
        id: scroller
        Layout.fillWidth: true
        Layout.fillHeight: true
        clip: true
        contentWidth: availableWidth

        ColumnLayout {
            width: scroller.availableWidth
            spacing: Theme.sp16

        // Page title
        RowLayout {
            Layout.fillWidth: true
            ColumnLayout {
                spacing: 2
                Text {
                    text: "Загрузка галереи"
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fontPageTitle
                    font.weight: Font.DemiBold
                    color: Theme.textPrimary
                }
                Text {
                    text: "Вставьте ссылку на модель или версию Civitai — параметры и фильтры применятся автоматически."
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fontCaption
                    color: Theme.textSecondary
                }
            }
            Item { Layout.fillWidth: true }
            AppButton {
                text: "Восстановить карусели"
                enabled: !controller.running
                onClicked: controller.startCarouselRepair()
            }
        }

        // Source card
        AppCard {
            Layout.fillWidth: true

            SectionHeader {
                title: "Источник"
                subtitle: "Поддерживаются ссылки civitai.com и civitai.red на модель или конкретную версию."
            }

            RowLayout {
                Layout.fillWidth: true
                spacing: Theme.sp8
                AppTextField {
                    id: urlField
                    Layout.fillWidth: true
                    placeholderText: "https://civitai.com/models/123456/model-name"
                    text: controller.url
                    invalid: text.length > 0 && !controller.urlValid
                    onTextEdited: controller.url = text
                }
                AppButton {
                    text: "Вставить"
                    onClicked: controller.pasteUrlFromClipboard()
                }
            }

            // Validation & detected target pill
            RowLayout {
                Layout.fillWidth: true
                spacing: Theme.sp8
                visible: controller.url.length > 0

                Rectangle {
                    radius: Theme.r8
                    color: controller.urlValid ? Theme.successSoft : Theme.dangerSoft
                    border.width: 1
                    border.color: controller.urlValid ? Theme.success : Theme.danger
                    implicitWidth: statusPillTxt.implicitWidth + Theme.sp16
                    implicitHeight: 26
                    Text {
                        id: statusPillTxt
                        anchors.centerIn: parent
                        text: controller.urlValid
                              ? ("Model ID: " + controller.detectedModelId + (controller.detectedVersionId ? "  ·  Version: " + controller.detectedVersionId : "  ·  Все версии"))
                              : "Некорректная ссылка Civitai"
                        font.family: Theme.fontFamily
                        font.pixelSize: Theme.fontCaption
                        font.weight: Font.Medium
                        color: controller.urlValid ? Theme.success : Theme.danger
                    }
                }

                Text {
                    visible: controller.urlValid && controller.modelTitle.length > 0
                    text: controller.modelTitle
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fontBody
                    font.weight: Font.DemiBold
                    color: Theme.textPrimary
                    Layout.fillWidth: true
                    elide: Text.ElideRight
                }
            }

            GridLayout {
                Layout.fillWidth: true
                columns: scroller.availableWidth >= 840 ? 2 : 1
                columnSpacing: Theme.sp16
                rowSpacing: Theme.sp8

                RowLayout {
                    Layout.fillWidth: true
                    spacing: Theme.sp8
                    AppTextField {
                        Layout.fillWidth: true
                        placeholderText: "Папка сохранения"
                        text: controller.outputDir
                        onTextEdited: controller.outputDir = text
                    }
                    AppButton {
                        text: "Обзор…"
                        onClicked: controller.browseOutputFolder()
                    }
                }

                RowLayout {
                    Layout.fillWidth: true
                    spacing: Theme.sp8
                    AppTextField {
                        Layout.fillWidth: true
                        placeholderText: "API key (необязательно)"
                        echoMode: page.showApiKey ? TextInput.Normal : TextInput.Password
                        text: controller.apiKey
                        onTextEdited: controller.apiKey = text
                    }
                    AppButton {
                        text: page.showApiKey ? "Скрыть" : "Показать"
                        onClicked: page.showApiKey = !page.showApiKey
                    }
                }
            }
        }

        // Download parameters card
        AppCard {
            Layout.fillWidth: true

            SectionHeader {
                title: "Параметры загрузки"
            }

            GridLayout {
                Layout.fillWidth: true
                columns: scroller.availableWidth >= 880 ? 4 : (scroller.availableWidth >= 560 ? 2 : 1)
                columnSpacing: Theme.sp12
                rowSpacing: Theme.sp12

                ColumnLayout {
                    Layout.fillWidth: true
                    spacing: Theme.sp4
                    Text { text: "Качество"; font.family: Theme.fontFamily; font.pixelSize: Theme.fontCaption; color: Theme.textSecondary }
                    AppComboBox {
                        Layout.fillWidth: true
                        model: ["Оригинал (HD)", "Быстрее (SD)"]
                        currentIndex: Math.max(0, model.indexOf(controller.quality))
                        onActivated: controller.quality = currentText
                    }
                }

                ColumnLayout {
                    Layout.fillWidth: true
                    spacing: Theme.sp4
                    Text { text: "Количество (0 — все)"; font.family: Theme.fontFamily; font.pixelSize: Theme.fontCaption; color: Theme.textSecondary }
                    AppTextField {
                        Layout.fillWidth: true
                        text: controller.imageLimit
                        validator: IntValidator { bottom: 0; top: 500000 }
                        onTextEdited: controller.imageLimit = text
                    }
                }

                ColumnLayout {
                    Layout.fillWidth: true
                    spacing: Theme.sp4
                    Text { text: "Сортировка"; font.family: Theme.fontFamily; font.pixelSize: Theme.fontCaption; color: Theme.textSecondary }
                    AppComboBox {
                        Layout.fillWidth: true
                        model: ["Most Reactions", "Most Comments", "Most Collected", "Newest", "Oldest", "Random"]
                        currentIndex: Math.max(0, model.indexOf(controller.sort))
                        onActivated: controller.sort = currentText
                    }
                }

                ColumnLayout {
                    Layout.fillWidth: true
                    spacing: Theme.sp4
                    Text { text: "Период"; font.family: Theme.fontFamily; font.pixelSize: Theme.fontCaption; color: Theme.textSecondary }
                    AppComboBox {
                        Layout.fillWidth: true
                        model: ["AllTime", "Year", "Month", "Week", "Day"]
                        currentIndex: Math.max(0, model.indexOf(controller.period))
                        onActivated: controller.period = currentText
                    }
                }

                ColumnLayout {
                    Layout.fillWidth: true
                    spacing: Theme.sp4
                    Text { text: "Версии модели"; font.family: Theme.fontFamily; font.pixelSize: Theme.fontCaption; color: Theme.textSecondary }
                    AppComboBox {
                        Layout.fillWidth: true
                        model: ["Общая галерея", "Равномерно по версиям"]
                        currentIndex: Math.max(0, model.indexOf(controller.versionDistribution))
                        onActivated: controller.versionDistribution = currentText
                    }
                }

                ColumnLayout {
                    Layout.fillWidth: true
                    spacing: Theme.sp4
                    Text { text: "Потоки (1–16)"; font.family: Theme.fontFamily; font.pixelSize: Theme.fontCaption; color: Theme.textSecondary }
                    AppComboBox {
                        Layout.fillWidth: true
                        model: ["1", "2", "3", "4", "5", "6", "8", "10", "12", "16"]
                        currentIndex: Math.max(0, model.indexOf(String(controller.workers)))
                        onActivated: controller.workers = parseInt(currentText)
                    }
                }

                Item { Layout.fillWidth: true; visible: scroller.availableWidth >= 880 }
                Item { Layout.fillWidth: true; visible: scroller.availableWidth >= 880 }
            }

            // Collapsible Advanced Section
            Rectangle {
                Layout.fillWidth: true
                height: 1
                color: Theme.border
            }

            RowLayout {
                Layout.fillWidth: true
                AppButton {
                    variant: "ghost"
                    text: (page.advancedOpen ? "▾ " : "▸ ") + "Дополнительные параметры"
                    onClicked: page.advancedOpen = !page.advancedOpen
                }
                Item { Layout.fillWidth: true }
                AppButton {
                    variant: "ghost"
                    text: "Настроить фильтры →"
                    onClicked: page.openFilters()
                }
            }

            ColumnLayout {
                id: advBox
                Layout.fillWidth: true
                spacing: Theme.sp8
                visible: opacity > 0.01
                opacity: page.advancedOpen ? 1.0 : 0.0
                Behavior on opacity { NumberAnimation { duration: Theme.animNormal } }

                GridLayout {
                    Layout.fillWidth: true
                    columns: scroller.availableWidth >= 780 ? 3 : 1
                    columnSpacing: Theme.sp12
                    rowSpacing: Theme.sp8

                    AppTextField {
                        Layout.fillWidth: true
                        placeholderText: "Base model (опционально)"
                        text: controller.baseModels
                        onTextEdited: controller.baseModels = text
                    }
                    AppTextField {
                        Layout.fillWidth: true
                        placeholderText: "Автор (username)"
                        text: controller.username
                        onTextEdited: controller.username = text
                    }
                    AppTextField {
                        Layout.fillWidth: true
                        placeholderText: "Tag ID(s) через запятую"
                        text: controller.tagIds
                        onTextEdited: controller.tagIds = text
                    }
                }

                Flow {
                    Layout.fillWidth: true
                    spacing: Theme.sp16
                    AppCheckBox {
                        text: "Скачать заново"
                        checked: controller.redownload
                        onToggled: controller.redownload = checked
                    }
                    AppCheckBox {
                        text: "Начать с первой страницы"
                        checked: controller.restartScan
                        onToggled: controller.restartScan = checked
                    }
                    AppCheckBox {
                        text: "Проверять ранее скачанные посты"
                        checked: controller.verifyExistingPosts
                        onToggled: controller.verifyExistingPosts = checked
                    }
                    AppCheckBox {
                        text: "Сохранять .txt метаданные"
                        checked: controller.saveMeta
                        onToggled: controller.saveMeta = checked
                    }
                    AppCheckBox {
                        text: "Создавать ZIP после загрузки"
                        checked: controller.createZip
                        onToggled: controller.createZip = checked
                    }
                }
            }
        }
    }
    }

    // Pinned Primary CTA Row (always visible at 1280x720+)
    RowLayout {
        Layout.fillWidth: true
        spacing: Theme.sp12

        AppButton {
            variant: "primary"
            large: true
            text: controller.createZip ? "Начать загрузку и создать ZIP" : "Начать загрузку"
            enabled: controller.urlValid && !controller.running
            onClicked: controller.startDownload()
        }

        AppButton {
            text: "Пакетная загрузка"
            onClicked: page.openBatch()
        }

        AppButton {
            variant: "ghost"
            text: "Открыть папку"
            onClicked: controller.openOutputFolder()
        }
    }
}
