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

        RowLayout {
            Layout.fillWidth: true
            ColumnLayout {
                spacing: Theme.sp4
                Text {
                    text: "Фильтры"
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fontPageTitle
                    font.weight: Font.DemiBold
                    color: Theme.textPrimary
                }
                Text {
                    text: "Настройте отбор изображений перед загрузкой."
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fontBody
                    color: Theme.textSecondary
                }
            }
            Item { Layout.fillWidth: true }
            AppButton {
                text: "Сохранить"
                variant: "primary"
                onClicked: {
                    if (controller.saveSettings())
                        toast.showToast("Настройки фильтров сохранены", "success")
                }
            }
        }

        AppCard {
            Layout.fillWidth: true
            cardPadding: Theme.sp24
            SectionHeader {
                title: "Профили фильтров"
                subtitle: "Сохраните текущий набор для повторного использования."
            }
            RowLayout {
                Layout.fillWidth: true
                AppComboBox {
                    id: profileChoice
                    Layout.fillWidth: true
                    model: controller.filterProfiles
                    enabled: count > 0
                    displayText: count > 0 ? currentText : "Нет сохранённых профилей"
                }
                AppButton {
                    text: "Применить"
                    enabled: profileChoice.count > 0
                    onClicked: {
                        if (controller.applyFilterProfile(profileChoice.currentText))
                            toast.showToast("Профиль применён", "success")
                    }
                }
                AppButton {
                    text: "Удалить"
                    enabled: profileChoice.count > 0
                    onClicked: {
                        confirmProfile.action = "delete"
                        confirmProfile.profileName = profileChoice.currentText
                        confirmProfile.open()
                    }
                }
            }
            Flow {
                Layout.fillWidth: true
                spacing: Theme.sp8
                AppButton {
                    text: "Сохранить как профиль…"
                    onClicked: { profileNameField.text = ""; profileDialog.open() }
                }
                AppButton {
                    text: "Сбросить дополнительные"
                    tooltipText: "Сбрасывает размеры, реакции и условия метаданных. Пол и рейтинг сохраняются."
                    onClicked: {
                        confirmProfile.action = "reset"
                        confirmProfile.profileName = ""
                        confirmProfile.open()
                    }
                }
            }
        }

        GridLayout {
            Layout.fillWidth: true
            columns: page.availableWidth >= 820 ? 2 : 1
            columnSpacing: Theme.sp16
            rowSpacing: Theme.sp16
            uniformCellWidths: true

            AppCard {
                Layout.fillWidth: true
                Layout.fillHeight: true
                cardPadding: Theme.sp24
                SectionHeader {
                    title: "Персонажи и формат"
                    subtitle: "Отбор по тегам и ориентации"
                }
                ColumnLayout {
                    Layout.fillWidth: true
                    spacing: Theme.sp4
                    Text {
                        text: "Ориентация"
                        font.family: Theme.fontFamily
                        font.pixelSize: Theme.fontCaption
                        font.weight: Font.Medium
                        color: Theme.textSecondary
                    }
                    AppComboBox {
                        Layout.fillWidth: true
                        model: ["Любая", "Портрет", "Альбом", "Квадрат"]
                        currentIndex: Math.max(0, model.indexOf(controller.orientation))
                        onActivated: controller.orientation = currentText
                    }
                }
                ColumnLayout {
                    Layout.fillWidth: true
                    spacing: Theme.sp4
                    Text {
                        text: "Пол персонажей"
                        font.family: Theme.fontFamily
                        font.pixelSize: Theme.fontCaption
                        font.weight: Font.Medium
                        color: Theme.textSecondary
                    }
                    AppComboBox {
                        Layout.fillWidth: true
                        model: ["Любой", "Только девушки", "Только парни"]
                        currentIndex: Math.max(0, model.indexOf(controller.gender))
                        onActivated: controller.gender = currentText
                    }
                }
                Rectangle {
                    Layout.fillWidth: true
                    implicitHeight: strictRow.implicitHeight + Theme.sp16
                    radius: Theme.r12
                    color: Theme.surfaceSecondary
                    RowLayout {
                        id: strictRow
                        anchors.left: parent.left
                        anchors.right: parent.right
                        anchors.verticalCenter: parent.verticalCenter
                        anchors.leftMargin: Theme.sp12
                        anchors.rightMargin: Theme.sp12
                        spacing: Theme.sp8
                        ColumnLayout {
                            Layout.fillWidth: true
                            spacing: 2
                            Text {
                                text: "Строгий режим"
                                font.family: Theme.fontFamily
                                font.pixelSize: Theme.fontBody
                                font.weight: Font.DemiBold
                                color: Theme.textPrimary
                            }
                            Text {
                                Layout.fillWidth: true
                                text: "Требует однозначных маркеров пола."
                                font.family: Theme.fontFamily
                                font.pixelSize: Theme.fontCaption
                                color: Theme.textSecondary
                                wrapMode: Text.WordWrap
                            }
                        }
                        AppSwitch {
                            text: ""
                            Accessible.name: "Строгий режим определения пола"
                            checked: controller.strictGender
                            enabled: controller.gender !== "Любой"
                            onToggled: controller.strictGender = checked
                        }
                    }
                }
                Item { Layout.fillHeight: true; Layout.minimumHeight: 0 }
            }

            AppCard {
                Layout.fillWidth: true
                Layout.fillHeight: true
                cardPadding: Theme.sp24
                SectionHeader {
                    title: "Размер и реакции"
                    subtitle: "Минимальные показатели изображения"
                }
                GridLayout {
                    Layout.fillWidth: true
                    columns: width >= 310 ? 2 : 1
                    columnSpacing: Theme.sp12
                    rowSpacing: Theme.sp8
                    ColumnLayout {
                        Layout.fillWidth: true
                        spacing: Theme.sp4
                        Text { text: "Ширина, px"; font.family: Theme.fontFamily; font.pixelSize: Theme.fontCaption; color: Theme.textSecondary }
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
                        Text { text: "Высота, px"; font.family: Theme.fontFamily; font.pixelSize: Theme.fontCaption; color: Theme.textSecondary }
                        AppTextField {
                            Layout.fillWidth: true
                            text: controller.minHeight
                            validator: IntValidator { bottom: 0; top: 32768 }
                            onTextEdited: controller.minHeight = text
                        }
                    }
                }
                ColumnLayout {
                    Layout.fillWidth: true
                    spacing: Theme.sp4
                    Text { text: "Минимум реакций"; font.family: Theme.fontFamily; font.pixelSize: Theme.fontCaption; color: Theme.textSecondary }
                    AppTextField {
                        Layout.fillWidth: true
                        text: controller.minReactions
                        validator: IntValidator { bottom: 0; top: 1000000 }
                        onTextEdited: controller.minReactions = text
                    }
                }
                Text {
                    Layout.fillWidth: true
                    text: "Значение 0 отключает соответствующее ограничение."
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fontCaption
                    color: Theme.textSecondary
                    wrapMode: Text.WordWrap
                }
            }
        }

        AppCard {
            Layout.fillWidth: true
            cardPadding: Theme.sp24
            SectionHeader {
                title: "Возрастной рейтинг"
                subtitle: "Выберите допустимые уровни контента."
            }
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
                    model: [{ lvl: 1, label: "PG" }, { lvl: 2, label: "PG-13" },
                            { lvl: 4, label: "R" }, { lvl: 8, label: "X" }, { lvl: 16, label: "XXX" }]
                    delegate: Rectangle {
                        property bool active: (levelsFlow.refreshTick >= 0) && controller.hasLevel(modelData.lvl)
                        radius: Theme.r12
                        color: active ? Theme.accentSoft : Theme.inputBg
                        border.color: active ? Theme.accent : Theme.inputBorder
                        implicitWidth: chipText.implicitWidth + 34
                        implicitHeight: 36
                        Text {
                            id: chipText
                            anchors.centerIn: parent
                            text: (parent.active ? "✓  " : "") + modelData.label
                            font.family: Theme.fontFamily
                            font.pixelSize: Theme.fontBody
                            font.weight: Font.DemiBold
                            color: parent.active ? Theme.accent : Theme.textSecondary
                        }
                        MouseArea {
                            anchors.fill: parent
                            cursorShape: Qt.PointingHandCursor
                            onClicked: controller.setLevel(modelData.lvl, !parent.active)
                        }
                    }
                }
            }
            Flow {
                Layout.fillWidth: true
                spacing: Theme.sp8
                AppButton { text: "SFW"; variant: "ghost"; onClicked: controller.setLevelPreset([1, 2]) }
                AppButton { text: "Без XXX"; variant: "ghost"; onClicked: controller.setLevelPreset([1, 2, 4, 8]) }
                AppButton { text: "Все"; variant: "ghost"; onClicked: controller.setLevelPreset([1, 2, 4, 8, 16]) }
            }
        }

        AppCard {
            Layout.fillWidth: true
            cardPadding: Theme.sp24
            SectionHeader {
                title: "Метаданные"
                subtitle: "Дополнительная проверка слов в positive prompt"
            }
            AppSwitch {
                text: "Требовать метаданные генерации"
                checked: controller.requireMeta
                onToggled: controller.requireMeta = checked
            }
            GridLayout {
                Layout.fillWidth: true
                columns: page.availableWidth >= 820 ? 2 : 1
                columnSpacing: Theme.sp12
                AppTextField {
                    Layout.fillWidth: true
                    placeholderText: "Обязательные слова через запятую"
                    text: controller.includeWords
                    onTextEdited: controller.includeWords = text
                }
                AppTextField {
                    Layout.fillWidth: true
                    placeholderText: "Исключить слова через запятую"
                    text: controller.excludeWords
                    onTextEdited: controller.excludeWords = text
                }
            }
        }

        AppCard {
            Layout.fillWidth: true
            cardPadding: Theme.sp24
            SectionHeader {
                title: "Чёрные списки"
                subtitle: "Правила применяются перед скачиванием."
            }
            RowLayout {
                Layout.fillWidth: true
                AppSwitch {
                    text: "Промпты"
                    checked: controller.skipPromptBlacklist
                    onToggled: controller.skipPromptBlacklist = checked
                }
                Item { Layout.fillWidth: true }
                AppButton { text: "Редактор промптов"; onClicked: page.openPromptBlacklist() }
            }
            RowLayout {
                Layout.fillWidth: true
                AppSwitch {
                    text: "Авторы"
                    checked: controller.skipAuthorBlacklist
                    onToggled: controller.skipAuthorBlacklist = checked
                }
                Item { Layout.fillWidth: true }
                AppButton { text: "Редактор авторов"; onClicked: page.openAuthorBlacklist() }
            }
        }
    }

    AppDialog {
        id: profileDialog
        heading: "Сохранить профиль"
        subtitle: "Текущие фильтры будут сохранены локально."
        width: Math.min(460, Overlay.overlay ? Overlay.overlay.width - 32 : 460)
        contentItem: ColumnLayout {
            spacing: Theme.sp12
            AppTextField {
                id: profileNameField
                Layout.fillWidth: true
                placeholderText: "Название профиля"
                maximumLength: 60
            }
            AppButton {
                Layout.alignment: Qt.AlignRight
                variant: "primary"
                text: "Сохранить"
                enabled: profileNameField.text.trim().length > 0
                onClicked: {
                    let name = profileNameField.text.trim()
                    let exists = controller.filterProfiles.some(p => p.toLowerCase() === name.toLowerCase())
                    if (exists) {
                        profileDialog.close()
                        confirmProfile.action = "overwrite"
                        confirmProfile.profileName = name
                        confirmProfile.open()
                    } else if (controller.saveFilterProfile(name)) {
                        profileDialog.close()
                        toast.showToast("Профиль сохранён", "success")
                    }
                }
            }
        }
    }

    AppDialog {
        id: confirmProfile
        property string action: ""
        property string profileName: ""
        heading: action === "delete" ? "Удалить профиль?" : action === "overwrite" ? "Заменить профиль?" : "Сбросить фильтры?"
        subtitle: action === "reset" ? "Размеры, реакции и условия метаданных будут сброшены." : profileName
        width: Math.min(460, Overlay.overlay ? Overlay.overlay.width - 32 : 460)
        contentItem: RowLayout {
            spacing: Theme.sp8
            Item { Layout.fillWidth: true }
            AppButton { text: "Отмена"; onClicked: confirmProfile.close() }
            AppButton {
                variant: confirmProfile.action === "delete" ? "danger" : "primary"
                text: "Подтвердить"
                onClicked: {
                    if (confirmProfile.action === "delete") {
                        if (controller.deleteFilterProfile(confirmProfile.profileName))
                            toast.showToast("Профиль удалён", "success")
                    } else if (confirmProfile.action === "overwrite") {
                        if (controller.saveFilterProfile(confirmProfile.profileName))
                            toast.showToast("Профиль сохранён", "success")
                    } else {
                        controller.resetAdditionalFilters()
                        toast.showToast("Дополнительные фильтры сброшены", "info")
                    }
                    confirmProfile.close()
                }
            }
        }
    }
}
