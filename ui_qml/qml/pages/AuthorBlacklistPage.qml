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
                text: "Чёрный список авторов"
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fontPageTitle
                font.weight: Font.DemiBold
                color: Theme.textPrimary
            }
            Text {
                text: "Заблокировано записей: " + controller.authorModel.rowCount() + " (username, ссылки на профиль или числовые ID)"
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fontCaption
                color: Theme.textSecondary
            }
        }
        Item { Layout.fillWidth: true }
        AppButton { text: "Импорт…"; onClicked: controller.importAuthorBlacklistDialog() }
        AppButton { text: "Экспорт…"; onClicked: controller.exportAuthorBlacklistDialog() }
    }

    AppCard {
        Layout.fillWidth: true
        RowLayout {
            Layout.fillWidth: true
            spacing: Theme.sp8
            AppTextField {
                id: bulkAuthorField
                Layout.fillWidth: true
                placeholderText: "username1, https://civitai.com/user/username2, 123456"
                onAccepted: addBtn.clicked()
            }
            AppButton {
                id: addBtn
                variant: "primary"
                text: "Добавить"
                enabled: bulkAuthorField.text.trim().length > 0
                onClicked: {
                    var added = controller.authorModel.addBulk(bulkAuthorField.text)
                    bulkAuthorField.text = ""
                    toast.showToast("Добавлено авторов: " + added, added > 0 ? "success" : "info")
                }
            }
        }

        RowLayout {
            Layout.fillWidth: true
            spacing: Theme.sp8
            AppTextField {
                Layout.fillWidth: true
                placeholderText: "Поиск по списку авторов…"
                onTextEdited: controller.authorModel.setSearch(text)
            }
            AppButton {
                variant: "danger"
                text: "Очистить всё"
                enabled: controller.authorModel.rowCount() > 0
                onClicked: controller.authorModel.clearAll()
            }
        }
    }

    AppCard {
        Layout.fillWidth: true
        Layout.fillHeight: true

        ListView {
            id: authorList
            Layout.fillWidth: true
            Layout.fillHeight: true
            clip: true
            spacing: Theme.sp4
            model: controller.authorModel

            EmptyState {
                anchors.centerIn: parent
                visible: authorList.count === 0
                iconGlyph: "⊘"
                title: "Список авторов пуст"
                description: "Добавьте username, ссылку на профиль Civitai или числовой ID автора."
            }

            delegate: Rectangle {
                width: authorList.width
                height: 40
                radius: Theme.r8
                color: Theme.surfaceSecondary

                RowLayout {
                    anchors.fill: parent
                    anchors.leftMargin: Theme.sp12
                    anchors.rightMargin: Theme.sp8
                    Text {
                        text: entry
                        font.family: Theme.fontFamily
                        font.pixelSize: Theme.fontBody
                        color: Theme.textPrimary
                        Layout.fillWidth: true
                        elide: Text.ElideRight
                    }
                    AppButton {
                        variant: "ghost"
                        text: "Удалить"
                        onClicked: controller.authorModel.removeEntry(entry)
                    }
                }
            }
        }
    }
}
