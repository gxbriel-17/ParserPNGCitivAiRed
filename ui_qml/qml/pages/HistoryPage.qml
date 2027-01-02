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
                text: "История и диагностика"
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fontPageTitle
                font.weight: Font.DemiBold
                color: Theme.textPrimary
            }
            Text {
                text: "Сводка завершённых и прерванных запусков: статистика фильтрации, ошибки и статус восстановления."
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fontCaption
                color: Theme.textSecondary
            }
        }
        Item { Layout.fillWidth: true }
        AppButton {
            variant: "danger"
            text: "Очистить историю"
            enabled: controller.historyModel.rowCount() > 0
            onClicked: controller.historyModel.clear()
        }
    }

    AppCard {
        Layout.fillWidth: true
        Layout.fillHeight: true

        ListView {
            id: histList
            Layout.fillWidth: true
            Layout.fillHeight: true
            clip: true
            spacing: Theme.sp8
            model: controller.historyModel

            EmptyState {
                anchors.centerIn: parent
                visible: histList.count === 0
                iconGlyph: "◷"
                title: "История запусков пуста"
                description: "После первой загрузки или восстановления каруселей здесь появится детальная сводка."
            }

            delegate: Rectangle {
                width: histList.width
                height: col.implicitHeight + Theme.sp16
                radius: Theme.r12
                color: histHover.hovered ? Theme.surfaceHover : Theme.surfaceSecondary
                border.width: 1
                border.color: histHover.hovered ? Theme.borderHover : Theme.border
                Behavior on color { ColorAnimation { duration: Theme.animFast } }
                Behavior on border.color { ColorAnimation { duration: Theme.animFast } }
                HoverHandler { id: histHover }

                ColumnLayout {
                    id: col
                    anchors.fill: parent
                    anchors.margins: Theme.sp8
                    spacing: Theme.sp4

                    RowLayout {
                        Layout.fillWidth: true
                        Text {
                            text: modelName || targetUrl
                            font.family: Theme.fontFamily
                            font.pixelSize: Theme.fontBody
                            font.weight: Font.DemiBold
                            color: Theme.textPrimary
                            Layout.fillWidth: true
                            elide: Text.ElideRight
                        }
                        Text {
                            text: status + " · " + timestamp
                            font.family: Theme.fontFamily
                            font.pixelSize: Theme.fontCaption
                            font.weight: Font.Medium
                            color: status.indexOf("Ошибка") >= 0 ? Theme.danger : Theme.success
                        }
                    }

                    Text {
                        text: "Получено API: " + apiItems + "  ·  Скачано: " + downloaded + "  ·  Пропущено: " + skipped + " (" + skipReasons + ")"
                        font.family: Theme.fontFamily
                        font.pixelSize: Theme.fontCaption
                        color: Theme.textSecondary
                        wrapMode: Text.WordWrap
                        Layout.fillWidth: true
                    }

                    Text {
                        text: "Ошибки API/сети: " + (apiErrors + networkErrors) + "  ·  Восстановление: " + recoveryStatus
                        font.family: Theme.fontFamily
                        font.pixelSize: Theme.fontCaption
                        color: Theme.textSecondary
                        wrapMode: Text.WordWrap
                        Layout.fillWidth: true
                    }
                }
            }
        }
    }
}
