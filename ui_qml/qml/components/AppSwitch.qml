import QtQuick
import QtQuick.Controls.Basic
import ".."

Switch {
    id: control
    font.family: Theme.fontFamily
    font.pixelSize: Theme.fontBody
    hoverEnabled: true

    indicator: Rectangle {
        implicitWidth: 44
        implicitHeight: 24
        x: control.leftPadding
        y: parent.height / 2 - height / 2
        radius: 12
        color: control.checked ? Theme.accent : (control.hovered ? Theme.surfaceHover : Theme.surfaceSecondary)
        border.width: 1
        border.color: control.checked ? Theme.accent : Theme.border

        Behavior on color { ColorAnimation { duration: Theme.animFast } }

        Rectangle {
            x: control.checked ? parent.width - width - 3 : 3
            y: 3
            width: 18
            height: 18
            radius: 9
            color: "#FFFFFF"
            Behavior on x { NumberAnimation { duration: Theme.animFast; easing.type: Easing.OutCubic } }
        }
    }

    contentItem: Text {
        text: control.text
        font: control.font
        color: control.enabled ? Theme.textPrimary : Theme.textSecondary
        verticalAlignment: Text.AlignVCenter
        leftPadding: control.indicator.width + Theme.sp8
    }
}
