import QtQuick
import QtQuick.Controls.Basic
import ".."

ToolTip {
    id: control
    delay: 350
    timeout: 4000
    padding: Theme.sp8

    contentItem: Text {
        text: control.text
        font.family: Theme.fontFamily
        font.pixelSize: Theme.fontCaption
        color: Theme.textPrimary
    }

    background: Rectangle {
        radius: Theme.r8
        color: Theme.surface
        border.width: 1
        border.color: Theme.border
    }
}
