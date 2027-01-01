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
                spacing: Theme.sp12
                property int refreshTick: 0
                Connections {
                    target: controller
                    function onSettingsChanged() { levelsFlow.refreshTick++ }
                }
                AppCheckBox { text: "PG"; checked: (levelsFlow.refreshTick >= 0) && controller.hasLevel(1); onToggled: controller.setLevel(1, checked) }
                AppCheckBox { text: "PG-13"; checked: (levelsFlow.refreshTick >= 0) && controller.hasLevel(2); onToggled: controller.setLevel(2, checked) }
                AppCheckBox { text: "R"; checked: (levelsFlow.refreshTick >= 0) && controller.hasLevel(4); onToggled: controller.setLevel(4, checked) }
                AppCheckBox { text: "X"; checked: (levelsFlow.refreshTick >= 0) && controller.hasLevel(8); onToggled: controller.setLevel(8, checked) }
                AppCheckBox { text: "XXX"; checked: (levelsFlow.refreshTick >= 0) && controller.hasLevel(16); onToggled: controller.setLevel(16, checked) }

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
