import QtQuick
import QtQuick.Layouts
import QtQuick.Controls.Basic
import ".."
import "../components"

ScrollView {
    id: page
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
                title: "Хранение настроек и совместимость"
                subtitle: "Используется единый файл конфигурации с legacy Tkinter GUI — ваши фильтры и пути сохраняются без потерь."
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
