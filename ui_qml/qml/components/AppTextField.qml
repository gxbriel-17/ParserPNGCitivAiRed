import QtQuick
import QtQuick.Controls.Basic
import ".."

TextField {
    id: control
    property bool invalid: false

    implicitHeight: Theme.inputHeight
    font.family: Theme.fontFamily
    font.pixelSize: Theme.fontBody
    color: Theme.textPrimary
    placeholderTextColor: Theme.textSecondary
    selectionColor: Theme.accent
    selectedTextColor: "#FFFFFF"
    leftPadding: Theme.sp12
    rightPadding: Theme.sp12
    verticalAlignment: TextInput.AlignVCenter
    selectByMouse: true

    background: Rectangle {
        radius: Theme.r12
        color: control.enabled ? Theme.surfaceSecondary : Theme.bg
        border.width: control.activeFocus ? 2 : 1
        border.color: {
            if (control.invalid) return Theme.danger
            if (control.activeFocus) return Theme.borderFocus
            return Theme.inputBorder
        }
        Behavior on border.color { ColorAnimation { duration: Theme.animFast } }
        Behavior on color { ColorAnimation { duration: Theme.animFast } }
    }
}
