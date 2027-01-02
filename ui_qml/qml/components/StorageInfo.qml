import QtQuick
import QtQuick.Layouts
import ".."

ColumnLayout {
    id: bar
    property string folder: ""
    readonly property string destination: controller.outputPathPreview(folder)
    Layout.fillWidth: true
    spacing: Theme.sp4

    Text {
        Layout.fillWidth: true
        text: "Папка сохранения: " + bar.destination
        color: Theme.textSecondary
        font.family: Theme.monoFamily
        font.pixelSize: Theme.fontCaption
        wrapMode: Text.WrapAnywhere
    }
    RowLayout {
        Layout.fillWidth: true
        spacing: Theme.sp8
        Text {
            Layout.fillWidth: true
            text: {
                let revision = controller.storageRevision
                return controller.storageInfo(bar.destination)
            }
            color: Theme.textSecondary
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fontCaption
            wrapMode: Text.WordWrap
        }
        AppButton {
            variant: "ghost"
            text: "Проверить место"
            tooltipText: "Проверить свободное место на диске назначения."
            onClicked: controller.inspectStorage(bar.destination)
        }
        AppButton {
            variant: "ghost"
            text: "Копировать путь"
            onClicked: controller.copyText(bar.destination)
        }
    }
}
