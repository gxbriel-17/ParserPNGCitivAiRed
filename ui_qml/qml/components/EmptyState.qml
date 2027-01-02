import QtQuick
import QtQuick.Layouts
import ".."

ColumnLayout {
    id: empty
    property string iconGlyph: "◌"
    property string title: "Нет данных"
    property string description: ""
    spacing: Theme.sp8
    Layout.fillWidth: true

    Text {
        Layout.alignment: Qt.AlignHCenter
        text: empty.iconGlyph
        font.pixelSize: 28
        color: Theme.textSecondary
    }
    Text {
        Layout.alignment: Qt.AlignHCenter
        text: empty.title
        font.family: Theme.fontFamily
        font.pixelSize: Theme.fontCardTitle
        font.weight: Font.DemiBold
        color: Theme.textPrimary
    }
    Text {
        visible: empty.description.length > 0
        Layout.alignment: Qt.AlignHCenter
        text: empty.description
        font.family: Theme.fontFamily
        font.pixelSize: Theme.fontCaption
        color: Theme.textSecondary
        horizontalAlignment: Text.AlignHCenter
        wrapMode: Text.WordWrap
        Layout.maximumWidth: 360
    }
}
