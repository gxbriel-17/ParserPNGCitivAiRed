import QtQuick
import QtQuick.Controls.Basic
import ".."

CheckBox {
    id: control
    property string tooltipText: ""
    font.family: Theme.fontFamily
    font.pixelSize: Theme.fontBody
    hoverEnabled: true

    indicator: Rectangle {
        implicitWidth: 20
        implicitHeight: 20
        x: control.leftPadding
        y: parent.height / 2 - height / 2
        radius: 6
        color: control.checked ? Theme.accent : (control.hovered ? Theme.surfaceHover : Theme.surfaceSecondary)
        border.width: control.activeFocus ? 2 : 1
        border.color: control.checked ? Theme.accent : (control.activeFocus ? Theme.borderFocus : Theme.border)

        Behavior on color { ColorAnimation { duration: Theme.animFast } }

        Text {
            anchors.centerIn: parent
            text: "✓"
            visible: control.checked
            color: "#FFFFFF"
            font.pixelSize: 12
            font.bold: true
        }
    }

    contentItem: Text {
        text: control.text
        font: control.font
        color: control.enabled ? Theme.textPrimary : Theme.textSecondary
        verticalAlignment: Text.AlignVCenter
        leftPadding: control.indicator.width + Theme.sp8
    }
    AppTooltip {
        visible: control.hovered && control.tooltipText.length > 0
        text: control.tooltipText
    }
}
