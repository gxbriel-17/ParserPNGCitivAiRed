import QtQuick
import QtQuick.Layouts
import QtQuick.Controls.Basic
import ".."
import "../components"

ScrollView {
    id: page
    signal openPromptBlacklist()
    signal openAuthorBlacklist()

    clip: true
    contentWidth: availableWidth

    ColumnLayout {
        width: page.availableWidth
        spacing: Theme.sp16

        Text {
            text: "Фильтры"
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fontPageTitle
            font.weight: Font.DemiBold
            color: Theme.textPrimary
        }

        // Group 1: Basic filters
        AppCard {
            Layout.fillWidth: true
            SectionHeader {
                title: "Основные фильтры"
                subtitle: "Определяют допустимые рейтинги, ориентацию, пол персонажей и минимальные параметры."
            }

            GridLayout {
                Layout.fillWidth: true
                columns: page.availableWidth >= 820 ? 2 : 1
                columnSpacing: Theme.sp16
                rowSpacing: Theme.sp12

                ColumnLayout {
                    Layout.fillWidth: true
                    spacing: Theme.sp4
                    Text { text: "Пол персонажей"; font.family: Theme.fontFamily; font.pixelSize: Theme.fontCaption; color: Theme.textSecondary }
                    AppComboBox {
                        Layout.fillWidth: true
                        model: ["Любой", "Только девушки", "Только парни"]
                        currentIndex: Math.max(0, model.indexOf(controller.gender))
                        onActivated: controller.gender = currentText
                    }
                }

                ColumnLayout {
                    Layout.fillWidth: true
                    spacing: Theme.sp4
                    Text { text: "Ориентация"; font.family: Theme.fontFamily; font.pixelSize: Theme.fontCaption; color: Theme.textSecondary }
                    AppComboBox {
                        Layout.fillWidth: true
                        model: ["Любая", "Портрет", "Альбом", "Квадрат"]
                        currentIndex: Math.max(0, model.indexOf(controller.orientation))
                        onActivated: controller.orientation = currentText
                    }
                }
            }

            AppSwitch {
                text: "Строгий режим определения пола (требует явных тегов пола, отклоняет неясные кадры)"
                checked: controller.strictGender
                enabled: controller.gender !== "Любой"
                onToggled: controller.strictGender = checked
            }

            GridLayout {
                Layout.fillWidth: true
                columns: page.availableWidth >= 680 ? 3 : 1
                columnSpacing: Theme.sp12
                rowSpacing: Theme.sp8

                ColumnLayout {
                    Layout.fillWidth: true
                    spacing: Theme.sp4
                    Text { text: "Мин. ширина (px)"; font.family: Theme.fontFamily; font.pixelSize: Theme.fontCaption; color: Theme.textSecondary }
                    AppTextField {
                        Layout.fillWidth: true
                        text: controller.minWidth
                        validator: IntValidator { bottom: 0; top: 32768 }
                        onTextEdited: controller.minWidth = text
                    }
                }
                ColumnLayout {
                    Layout.fillWidth: true
                    spacing: Theme.sp4
                    Text { text: "Мин. высота (px)"; font.family: Theme.fontFamily; font.pixelSize: Theme.fontCaption; color: Theme.textSecondary }
                    AppTextField {
                        Layout.fillWidth: true
                        text: controller.minHeight
                        validator: IntValidator { bottom: 0; top: 32768 }
                        onTextEdited: controller.minHeight = text
                    }
                }
                ColumnLayout {
                    Layout.fillWidth: true
                    spacing: Theme.sp4
                    Text { text: "Мин. реакций"; font.family: Theme.fontFamily; font.pixelSize: Theme.fontCaption; color: Theme.textSecondary }
                    AppTextField {
                        Layout.fillWidth: true
                        text: controller.minReactions
                        validator: IntValidator { bottom: 0; top: 1000000 }
                        onTextEdited: controller.minReactions = text
                    }
                }
            }

            Text { text: "Уровни рейтинга (browsingLevel)"; font.family: Theme.fontFamily; font.pixelSize: Theme.fontCaption; color: Theme.textSecondary }
            Flow {
                id: levelsFlow
                Layout.fillWidth: true
                spacing: Theme.sp8
                property int refreshTick: 0
                Connections {
                    target: controller
                    function onSettingsChanged() { levelsFlow.refreshTick++ }
                }
                Repeater {
                    model: [
                        { lvl: 1, label: "PG" },
                        { lvl: 2, label: "PG-13" },
                        { lvl: 4, label: "R" },
                        { lvl: 8, label: "X" },
                        { lvl: 16, label: "XXX" }
                    ]
                    delegate: Rectangle {
                        property bool active: (levelsFlow.refreshTick >= 0) && controller.hasLevel(modelData.lvl)
                        radius: Theme.r12
                        color: active ? Theme.accentSoft : Theme.surfaceSecondary
                        border.width: 1
                        border.color: active ? Theme.accent : Theme.inputBorder
                        implicitWidth: pillRow.implicitWidth + Theme.sp16
                        implicitHeight: Theme.btnHeight
                        Behavior on color { ColorAnimation { duration: Theme.animFast } }
                        RowLayout {
                            id: pillRow
                            anchors.centerIn: parent
                            spacing: 6
                            Rectangle {
                                width: 16
                                height: 16
                                radius: 5
                                color: active ? Theme.accent : Theme.surface
                                border.width: 1
                                border.color: active ? Theme.accent : Theme.inputBorder
                                Text {
                                    anchors.centerIn: parent
                                    text: "✓"
                                    visible: active
                                    color: "#FFFFFF"
                                    font.pixelSize: 10
                                    font.bold: true
                                }
                            }
                            Text {
                                text: modelData.label
                                font.family: Theme.fontFamily
                                font.pixelSize: Theme.fontBody
                                font.weight: active ? Font.DemiBold : Font.Medium
                                color: active ? Theme.accent : Theme.textPrimary
                            }
                        }
                        MouseArea {
                            anchors.fill: parent
                            cursorShape: Qt.PointingHandCursor
                            onClicked: controller.setLevel(modelData.lvl, !active)
                        }
                    }
                }

                AppButton { text: "SFW"; onClicked: controller.setLevelPreset([1, 2]) }
                AppButton { text: "Без XXX"; onClicked: controller.setLevelPreset([1, 2, 4, 8]) }
                AppButton { text: "Все"; onClicked: controller.setLevelPreset([1, 2, 4, 8, 16]) }
            }
        }

        // Group 2: Metadata
        AppCard {
            Layout.fillWidth: true
            SectionHeader {
                title: "Метаданные и слова в промпте"
            }

            AppSwitch {
                text: "Только с метаданными генерации (пропускать картинки без промпта)"
                checked: controller.requireMeta
                onToggled: controller.requireMeta = checked
            }

            GridLayout {
                Layout.fillWidth: true
                columns: page.availableWidth >= 780 ? 2 : 1
                columnSpacing: Theme.sp12
                rowSpacing: Theme.sp8

                AppTextField {
                    Layout.fillWidth: true
                    placeholderText: "Обязательные слова (через запятую)"
                    text: controller.includeWords
                    onTextEdited: controller.includeWords = text
                }
                AppTextField {
                    Layout.fillWidth: true
                    placeholderText: "Исключить слова (через запятую)"
                    text: controller.excludeWords
                    onTextEdited: controller.excludeWords = text
                }
            }
        }

        // Group 3: Blacklists
        AppCard {
            Layout.fillWidth: true
            SectionHeader {
                title: "Чёрные списки"
                subtitle: "Фильтры применяются перед скачиванием. Пропуски учитываются в статистике и журнале."
            }

            RowLayout {
                Layout.fillWidth: true
                AppSwitch {
                    text: "Фильтр нежелательных промптов"
                    checked: controller.skipPromptBlacklist
                    onToggled: controller.skipPromptBlacklist = checked
                }
                Item { Layout.fillWidth: true }
                AppButton {
                    text: "Открыть редактор промптов →"
                    onClicked: page.openPromptBlacklist()
                }
            }

            RowLayout {
                Layout.fillWidth: true
                AppSwitch {
                    text: "Чёрный список авторов"
                    checked: controller.skipAuthorBlacklist
                    onToggled: controller.skipAuthorBlacklist = checked
                }
                Item { Layout.fillWidth: true }
                AppButton {
                    text: "Открыть список авторов →"
                    onClicked: page.openAuthorBlacklist()
                }
            }
        }
    }
}
