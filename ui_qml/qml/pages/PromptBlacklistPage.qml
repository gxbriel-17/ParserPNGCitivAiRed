import QtQuick
import QtQuick.Layouts
import QtQuick.Controls.Basic
import ".."
import "../components"

ColumnLayout {
    id: page
    spacing: Theme.sp16

    property string statsText: ""
    function refreshStats() {
        var cats = controller.promptModel.rowCount()
        statsText = "Категорий в списке: " + cats
    }
    Component.onCompleted: refreshStats()

    RowLayout {
        Layout.fillWidth: true
        ColumnLayout {
            spacing: 2
            Text {
                text: "Чёрный список промптов"
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fontPageTitle
                font.weight: Font.DemiBold
                color: Theme.textPrimary
            }
            Text {
                text: page.statsText
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fontCaption
                color: Theme.textSecondary
            }
        }
        Item { Layout.fillWidth: true }
        AppButton { text: "Импорт JSON…"; onClicked: controller.importPromptBlacklistDialog() }
        AppButton { text: "Экспорт JSON…"; onClicked: controller.exportPromptBlacklistDialog() }
    }

    // Positive-prompt notice banner
    Rectangle {
        Layout.fillWidth: true
        radius: Theme.r12
        color: Theme.accentSoft
        border.width: 1
        border.color: Theme.accent
        implicitHeight: noticeTxt.implicitHeight + Theme.sp16
        Text {
            id: noticeTxt
            anchors.fill: parent
            anchors.margins: Theme.sp8
            text: "Проверяется только positive prompt (текст до Negative prompt:), а не само изображение. Если API не вернул метаданные, картинка не может быть проверена по словам."
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fontCaption
            color: Theme.textPrimary
            wrapMode: Text.WordWrap
        }
    }

    // Search + create category
    AppCard {
        Layout.fillWidth: true
        RowLayout {
            Layout.fillWidth: true
            spacing: Theme.sp8
            AppTextField {
                Layout.fillWidth: true
                placeholderText: "Поиск категории или слова…"
                onTextEdited: controller.promptModel.setSearch(text)
            }
            AppTextField {
                id: newCatField
                Layout.preferredWidth: 220
                placeholderText: "Новая категория…"
            }
            AppButton {
                text: "Создать"
                enabled: newCatField.text.trim().length > 0
                onClicked: {
                    if (controller.promptModel.createCategory(newCatField.text)) {
                        newCatField.text = ""
                        page.refreshStats()
                    }
                }
            }
        }
    }

    // Category list (virtualized)
    ListView {
        id: catList
        Layout.fillWidth: true
        Layout.fillHeight: true
        clip: true
        spacing: Theme.sp8
        model: controller.promptModel

        delegate: AppCard {
            width: catList.width
            cardPadding: Theme.sp12

            RowLayout {
                Layout.fillWidth: true
                spacing: Theme.sp8

                AppSwitch {
                    checked: enabled
                    onToggled: controller.promptModel.setCategoryEnabled(index, checked)
                }

                ColumnLayout {
                    Layout.fillWidth: true
                    spacing: 2
                    Text {
                        text: name
                        font.family: Theme.fontFamily
                        font.pixelSize: Theme.fontCardTitle
                        font.weight: Font.DemiBold
                        color: enabled ? Theme.textPrimary : Theme.textSecondary
                        elide: Text.ElideRight
                        Layout.fillWidth: true
                    }
                    Text {
                        text: wordCount + " слов" + (enabled ? " · активна" : " · отключена")
                        font.family: Theme.fontFamily
                        font.pixelSize: Theme.fontCaption
                        color: Theme.textSecondary
                    }
                }

                AppButton {
                    variant: "ghost"
                    text: expanded ? "Свернуть ▴" : "Слова ▾"
                    onClicked: controller.promptModel.toggleExpanded(index)
                }
            }

            ColumnLayout {
                Layout.fillWidth: true
                visible: expanded
                spacing: Theme.sp8

                RowLayout {
                    Layout.fillWidth: true
                    spacing: Theme.sp8
                    AppTextField {
                        id: addWordField
                        Layout.fillWidth: true
                        placeholderText: "Добавить слово или фразу в «" + name + "»…"
                        onAccepted: {
                            controller.promptModel.addWord(index, text)
                            text = ""
                        }
                    }
                    AppButton {
                        text: "Добавить"
                        onClicked: {
                            controller.promptModel.addWord(index, addWordField.text)
                            addWordField.text = ""
                        }
                    }
                }

                Flow {
                    Layout.fillWidth: true
                    spacing: Theme.sp4
                    Repeater {
                        model: words
                        delegate: Rectangle {
                            radius: Theme.r8
                            color: Theme.surfaceSecondary
                            border.width: 1
                            border.color: Theme.border
                            implicitWidth: chipRow.implicitWidth + Theme.sp12
                            implicitHeight: 28
                            RowLayout {
                                id: chipRow
                                anchors.centerIn: parent
                                spacing: 6
                                Text {
                                    text: modelData
                                    font.family: Theme.fontFamily
                                    font.pixelSize: Theme.fontCaption
                                    color: Theme.textPrimary
                                }
                                Text {
                                    text: "✕"
                                    font.pixelSize: 11
                                    color: Theme.textSecondary
                                    MouseArea {
                                        anchors.fill: parent
                                        cursorShape: Qt.PointingHandCursor
                                        onClicked: controller.promptModel.removeWord(index, modelData)
                                    }
                                }
                            }
                        }
                    }
                }
            }
        }
    }
}
