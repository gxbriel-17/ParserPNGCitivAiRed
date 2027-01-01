import QtQuick
import QtQuick.Controls.Basic
import ".."

Button {
    id: control
    property string glyph: "⚙"
    property string tooltipText: ""

    implicitWidth: Theme.btnHeight
    implicitHeight: Theme.btnHeight
    hoverEnabled: true

    background: Rectangle {
        radius: Theme.r12
        color: control.down ? Theme.surfaceHover : (control.hovered ? Theme.surfaceSecondary : "transparent")
        border.width: control.activeFocus ? 2 : 0
        border.color: Theme.borderFocus
        Behavior on color { ColorAnimation { duration: Theme.animFast } }
    }

    contentItem: Text {
        text: control.glyph
        font.family: Theme.fontFamily
        font.pixelSize: 16
        color: control.enabled ? Theme.textPrimary : Theme.textSecondary
        horizontalAlignment: Text.AlignHCenter
        verticalAlignment: Text.AlignVCenter
    }

    AppTooltip {
        visible: control.hovered && control.tooltipText.length > 0
        text: control.tooltipText
    }
}
