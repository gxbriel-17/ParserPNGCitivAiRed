import QtQuick
import QtQuick.Controls.Basic
import ".."

ToolTip {
    id: control
    property string shortcut: ""
    delay: 550
    timeout: 8000
    padding: Theme.sp12

    contentItem: Column {
        spacing: 6
        Text {
            width: Math.min(320, implicitWidth)
            text: control.text
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fontCaption
            color: "#F2F4F8"
            wrapMode: Text.WordWrap
        }
        Rectangle {
            visible: control.shortcut.length > 0
            width: hint.implicitWidth + 12
            height: hint.implicitHeight + 6
            radius: 5
            color: "#394353"
            Text {
                id: hint
                anchors.centerIn: parent
                text: control.shortcut
                font.family: Theme.monoFamily
                font.pixelSize: 12
                color: "#C7D8FF"
            }
        }
    }

    background: Rectangle {
        radius: Theme.r12
        color: "#242A35"
        border.width: 1
        border.color: "#465164"
    }
}
