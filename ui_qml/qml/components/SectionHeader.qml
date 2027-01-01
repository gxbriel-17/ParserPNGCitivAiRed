import QtQuick
import QtQuick.Layouts
import ".."

ColumnLayout {
    id: header
    property string title: ""
    property string subtitle: ""
    spacing: 2

    Text {
        text: header.title
        font.family: Theme.fontFamily
        font.pixelSize: Theme.fontCardTitle
        font.weight: Font.DemiBold
        color: Theme.textPrimary
        Layout.fillWidth: true
        elide: Text.ElideRight
    }

    Text {
        visible: header.subtitle.length > 0
        text: header.subtitle
        font.family: Theme.fontFamily
        font.pixelSize: Theme.fontCaption
        color: Theme.textSecondary
        wrapMode: Text.WordWrap
        Layout.fillWidth: true
    }
}
