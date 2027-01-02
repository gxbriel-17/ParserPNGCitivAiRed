import QtQuick
import QtQuick.Layouts
import QtQuick.Controls.Basic
import ".."
import "../components"

ScrollView {
    id: page
    signal openSection(int index)
    clip: true
    contentWidth: availableWidth

    ColumnLayout {
        width: page.availableWidth
        spacing: Theme.sp16

        Text {
            text: "Настройки"
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fontPageTitle
            font.weight: Font.DemiBold
            color: Theme.textPrimary
        }

        AppCard {
            Layout.fillWidth: true
            SectionHeader { title: "Разделы" }
            RowLayout {
                AppButton { text: "Фильтры"; onClicked: page.openSection(2) }
                AppButton { text: "ЧС промптов"; onClicked: page.openSection(3) }
                AppButton { text: "ЧС авторов"; onClicked: page.openSection(4) }
                AppButton { text: "История"; onClicked: page.openSection(5) }
            }
        }

        AppCard {
            Layout.fillWidth: true
            SectionHeader {
                title: "Внешний вид и поведение"
            }

            AppSwitch {
                text: "Тёмная тема оформления"
                checked: controller.darkMode
                onToggled: controller.darkMode = checked
            }

            AppSwitch {
                text: "Плавные анимации переходов (120–180 мс)"
                checked: controller.animationsEnabled
                onToggled: controller.animationsEnabled = checked
            }
        }

        AppCard {
            Layout.fillWidth: true
            SectionHeader {
                title: "Пресеты загрузки"
                subtitle: "Сохраните текущие фильтры, сортировку, лимит и стратегию."
            }
            AppTextField {
                id: presetName
                Layout.fillWidth: true
                placeholderText: "Имя нового пресета"
            }
            RowLayout {
                AppButton {
                    text: "Сохранить текущий"
                    enabled: presetName.text.trim().length > 0
                    onClicked: controller.saveDownloadPreset(presetName.text.trim())
                }
                AppButton { text: "Импорт"; onClicked: controller.importDownloadPreset() }
            }
            AppComboBox {
                id: presetList
                Layout.fillWidth: true
                model: controller.downloadPresets
            }
            RowLayout {
                AppButton { text: "Применить"; enabled: presetList.currentIndex >= 0; onClicked: controller.applyDownloadPreset(presetList.currentText) }
                AppButton { text: "Переименовать"; enabled: presetList.currentIndex >= 0 && presetName.text.trim().length > 0; onClicked: controller.renameDownloadPreset(presetList.currentText, presetName.text.trim()) }
                AppButton { text: "Экспорт"; enabled: presetList.currentIndex >= 0; onClicked: controller.exportDownloadPreset(presetList.currentText) }
                AppButton { text: "Удалить"; enabled: presetList.currentIndex >= 0; onClicked: controller.deleteDownloadPreset(presetList.currentText) }
            }
        }

        AppCard {
            Layout.fillWidth: true
            SectionHeader {
                title: "Хранение настроек и совместимость"
                subtitle: "Настройки QML сохраняются автоматически. Старые настройки импортируются при первом запуске."
            }

            Text {
                text: "Файл настроек: " + controller.settingsFilePath
                font.family: Theme.monoFamily
                font.pixelSize: Theme.fontCaption
                color: Theme.textSecondary
                wrapMode: Text.WrapAnywhere
                Layout.fillWidth: true
            }

            RowLayout {
                spacing: Theme.sp8
                AppButton {
                    text: "Сохранить настройки сейчас"
                    onClicked: {
                        if (controller.saveSettings())
                            toast.showToast("Настройки сохранены.", "success")
                    }
                }
                AppButton {
                    text: "Открыть папку загрузок"
                    onClicked: controller.openOutputFolder()
                }
            }
        }
    }
}
