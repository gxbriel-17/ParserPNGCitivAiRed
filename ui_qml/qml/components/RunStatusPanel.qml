import QtQuick
import QtQuick.Layouts
import ".."

Rectangle {
    id: panel
    property bool logExpanded: false
    readonly property bool condensed: logExpanded
    property bool filtersExpanded: false
    signal toggleLog()
    Layout.fillWidth: true
    color: Theme.chromeBg
    border.width: 1
    border.color: Theme.border
    implicitHeight: body.implicitHeight + (condensed ? Theme.sp12 : Theme.sp24)

    function duration(seconds) {
        let h = Math.floor(seconds / 3600)
        let m = Math.floor(seconds / 60) % 60
        let s = seconds % 60
        return (h ? h + ":" : "") + String(m).padStart(2, "0") + ":" + String(s).padStart(2, "0")
    }
    readonly property bool stageKnown: controller.stageTotal > 0
    readonly property real total: stageKnown ? controller.stageTotal : controller.primaryLimit
    readonly property real done: stageKnown ? controller.stageDone : controller.primaryCount
    readonly property bool known: total > 0
    readonly property int percent: known ? Math.min(100, Math.round(done * 100 / total)) : 0

    Timer {
        interval: 1000
        repeat: true
        running: controller.running
        onTriggered: controller.refreshRunClock()
    }

    ColumnLayout {
        id: body
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.verticalCenter: parent.verticalCenter
        anchors.leftMargin: Theme.sp24
        anchors.rightMargin: Theme.sp24
        spacing: Theme.sp8

        RowLayout {
            Layout.fillWidth: true
            spacing: Theme.sp12
            Rectangle {
                implicitWidth: 10; implicitHeight: 10; radius: 5
                color: controller.running ? Theme.accent : (controller.errorCount > 0 ? Theme.warning : Theme.success)
            }
            Text {
                text: controller.running ? controller.currentOperation : (controller.currentOperation === "Ожидание" ? "Готово к работе" : controller.currentOperation)
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fontCardTitle
                font.weight: Font.DemiBold
                color: Theme.textPrimary
                Layout.fillWidth: true
                elide: Text.ElideRight
            }
            AppButton {
                visible: controller.running
                variant: "danger"
                text: "Остановить"
                tooltipText: "Остановить текущую операцию"
                shortcutHint: "Ctrl + Shift + Enter"
                onClicked: controller.stopProcess()
            }
            AppButton {
                variant: "ghost"
                text: panel.logExpanded ? "Скрыть журнал ▾" : "Журнал ▴"
                tooltipText: "Показать подробный журнал событий"
                shortcutHint: "Ctrl + J"
                onClicked: panel.toggleLog()
            }
        }
        RowLayout {
            visible: controller.running
            Layout.fillWidth: true
            Text {
                text: controller.stageName
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fontBody
                font.weight: Font.Medium
                color: Theme.textPrimary
                Layout.fillWidth: true
            }
            Text {
                text: panel.known ? Math.min(panel.done, panel.total) + " / " + panel.total
                      + (controller.stageName === "Проверка каруселей" ? " постов" : "")
                      + "  ·  " + panel.percent + "%" : "Объём уточняется"
                font.family: Theme.monoFamily
                font.pixelSize: Theme.fontBody
                color: Theme.textSecondary
            }
        }
        AppProgressBar {
            visible: controller.running
            Layout.fillWidth: true
            Layout.preferredHeight: 12
            from: 0
            to: Math.max(1, panel.total)
            value: Math.min(panel.done, Math.max(1, panel.total))
            indeterminate: !panel.known
        }
        RowLayout {
            visible: controller.running && controller.batchTotal > 0
            Layout.fillWidth: true
            Text {
                text: "Пакет: " + controller.batchDone + " / " + controller.batchTotal
                color: Theme.textSecondary
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fontCaption
            }
            AppProgressBar {
                Layout.fillWidth: true
                from: 0
                to: Math.max(1, controller.batchTotal)
                value: controller.batchDone
            }
        }
        RowLayout {
            visible: !panel.condensed && (controller.running || controller.currentOperation !== "Ожидание")
            Layout.fillWidth: true
            spacing: Theme.sp16
            Text {
                text: "Основные  " + controller.primaryCount + (controller.primaryLimit > 0 ? " / " + controller.primaryLimit : " · без лимита основных")
                color: Theme.textPrimary
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fontBody
                font.weight: Font.Medium
            }
            Text {
                text: "Докачка каруселей  +" + controller.carouselExtraCount
                color: Theme.accent
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fontBody
            }
        }
        Text {
            visible: controller.running && controller.cdnStatus.length > 0
            text: controller.cdnStatus
            color: Theme.textSecondary
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fontCaption
        }
        RowLayout {
            visible: controller.running || controller.currentOperation !== "Ожидание"
            Layout.fillWidth: true
            spacing: Theme.sp16
            Text {
                visible: panel.condensed
                text: "Основные " + controller.primaryCount + (controller.primaryLimit > 0 ? " / " + controller.primaryLimit : "") +
                      " · Карусели +" + controller.carouselExtraCount
                color: Theme.accent
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fontCaption
            }
            Repeater {
                model: [
                    { label: "Скачано", value: controller.downloadedCount, tint: Theme.success },
                    { label: "Пропущено", value: controller.skippedCount, tint: Theme.textSecondary },
                    { label: "Ошибки", value: controller.errorCount, tint: controller.errorCount ? Theme.danger : Theme.textSecondary },
                    { label: "API элементов", value: controller.apiItemsCount, tint: Theme.textSecondary }
                ]
                Text {
                    text: modelData.label + "  " + modelData.value
                    color: modelData.tint
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fontCaption
                    font.weight: Font.Medium
                }
            }
            Item { Layout.fillWidth: true }
            Text {
                visible: controller.running && (panel.stageKnown ? controller.stageRate > 0 : controller.elapsedSeconds >= 5 && controller.downloadRate > 0)
                text: (panel.stageKnown ? controller.stageRate : controller.downloadRate).toFixed(1) + (controller.stageName === "Проверка каруселей" ? " постов/с" : " изобр./с")
                color: Theme.textSecondary
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fontCaption
            }
            Text {
                visible: controller.running
                text: "Время " + panel.duration(controller.elapsedSeconds)
                color: Theme.textSecondary
                font.family: Theme.monoFamily
                font.pixelSize: Theme.fontCaption
            }
            Text {
                visible: controller.running && controller.etaText.length > 0
                text: "Осталось " + controller.etaText
                color: Theme.textSecondary
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fontCaption
            }
        }
        Text {
            visible: !panel.condensed && controller.running && !controller.statusText.startsWith("Скачано:")
            Layout.fillWidth: true
            text: controller.statusText
            elide: Text.ElideRight
            color: Theme.textSecondary
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fontCaption
        }
        AppButton {
            visible: controller.filterSummary.length > 0
            variant: "ghost"
            text: panel.filtersExpanded ? "Скрыть статистику фильтров ▾" : "Статистика фильтров ▴"
            onClicked: panel.filtersExpanded = !panel.filtersExpanded
        }
        Text {
            visible: panel.filtersExpanded && controller.filterSummary.length > 0
            Layout.fillWidth: true
            text: controller.filterSummary
            wrapMode: Text.Wrap
            color: Theme.textSecondary
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fontCaption
        }
    }
}
