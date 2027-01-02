import QtQuick
import QtQuick.Layouts
import QtQuick.Controls.Basic
import ".."
import "../components"

ColumnLayout {
    id: page
    spacing: Theme.sp16
    onVisibleChanged: if (visible) controller.refreshCollections()

    RowLayout {
        Layout.fillWidth: true
        ColumnLayout {
            Layout.fillWidth: true
            Text { text: "Коллекции"; font.family: Theme.fontFamily; font.pixelSize: Theme.fontPageTitle; font.weight: Font.DemiBold; color: Theme.textPrimary }
            Text { text: "Коллекции в выбранной папке сохранения."; color: Theme.textSecondary; font.family: Theme.fontFamily }
        }
        AppButton { text: "Обновить список"; onClicked: controller.refreshCollections() }
    }

    ListView {
        id: list
        Layout.fillWidth: true
        Layout.fillHeight: true
        clip: true
        spacing: Theme.sp8
        model: controller.collections
        ScrollBar.vertical: ScrollBar { }
        delegate: AppCard {
            required property var modelData
            required property int index
            width: list.width
            SectionHeader { title: modelData.name; subtitle: modelData.state }
            Text {
                text: modelData.count + " изображений · " + (modelData.bytes / 1048576).toFixed(1) + " МБ · " +
                      (modelData.latest ? new Date(modelData.latest * 1000).toLocaleDateString() : "дата неизвестна")
                color: Theme.textSecondary
                font.family: Theme.fontFamily
            }
            RowLayout {
                AppButton { text: "Открыть"; onClicked: controller.openCollectionAt(index) }
                AppButton { text: "Проверить"; enabled: !controller.running; onClicked: controller.auditCollectionAt(index) }
                AppButton { text: "Обновить"; enabled: !controller.running && modelData.url.length > 0; onClicked: controller.updateCollectionAt(index) }
            }
        }
    }

    Text {
        visible: list.count === 0
        text: "Коллекции не найдены. Проверьте папку сохранения на странице скачивания."
        color: Theme.textSecondary
        wrapMode: Text.Wrap
        Layout.fillWidth: true
    }
}
