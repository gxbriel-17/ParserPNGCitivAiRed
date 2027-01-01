import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import ".."

Dialog {
    id: dialog
    property string heading: ""
    property string subtitle: ""
    modal: true
    anchors.centerIn: Overlay.overlay
    padding: Theme.sp24

    background: Rectangle {
        radius: Theme.r20
        color: Theme.surface
        border.width: 1
        border.color: Theme.border
    }

    header: ColumnLayout {
        spacing: Theme.sp4
        visible: dialog.heading.length > 0
        Text {
            Layout.leftMargin: Theme.sp24
            Layout.rightMargin: Theme.sp24
            Layout.topMargin: Theme.sp24
            text: dialog.heading
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fontSection
            font.weight: Font.DemiBold
            color: Theme.textPrimary
        }
        Text {
            Layout.leftMargin: Theme.sp24
            Layout.rightMargin: Theme.sp24
            Layout.bottomMargin: Theme.sp8
            visible: dialog.subtitle.length > 0
            text: dialog.subtitle
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fontCaption
            color: Theme.textSecondary
            wrapMode: Text.WordWrap
            Layout.fillWidth: true
        }
    }
}
