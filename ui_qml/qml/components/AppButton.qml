import QtQuick
import QtQuick.Controls.Basic
import ".."

Button {
    id: control
    property string variant: "secondary" // "primary" | "secondary" | "ghost" | "danger"
    property bool large: false

    implicitHeight: large ? Theme.btnHeightLg : Theme.btnHeight
    implicitWidth: Math.max(88, contentItem.implicitWidth + Theme.sp24)
    font.family: Theme.fontFamily
    font.pixelSize: Theme.fontBody
    font.weight: variant === "primary" ? Font.DemiBold : Font.Medium
    hoverEnabled: true

    background: Rectangle {
        radius: Theme.r12
        color: {
            if (!control.enabled)
                return Theme.surfaceSecondary
            if (control.variant === "primary") {
                if (control.down) return Theme.accentPressed
                if (control.hovered) return Theme.accentHover
                return Theme.accent
            }
            if (control.variant === "danger") {
                if (control.down) return Theme.danger
                if (control.hovered) return Theme.dangerSoft
                return Theme.surfaceSecondary
            }
            if (control.variant === "ghost") {
                if (control.down) return Theme.surfaceHover
                if (control.hovered) return Theme.surfaceSecondary
                return "transparent"
            }
            // secondary
            if (control.down) return Theme.surfaceHover
            if (control.hovered) return Theme.surfaceHover
            return Theme.surfaceSecondary
        }
        border.width: control.activeFocus ? 2 : (control.variant === "secondary" ? 1 : 0)
        border.color: control.activeFocus ? Theme.borderFocus : Theme.border

        Behavior on color {
            ColorAnimation { duration: Theme.animFast }
        }
    }

    contentItem: Text {
        text: control.text
        font: control.font
        color: {
            if (!control.enabled) return Theme.textSecondary
            if (control.variant === "primary") return "#FFFFFF"
            if (control.variant === "danger" && control.down) return "#FFFFFF"
            if (control.variant === "danger") return Theme.danger
            return Theme.textPrimary
        }
        horizontalAlignment: Text.AlignHCenter
        verticalAlignment: Text.AlignVCenter
        elide: Text.ElideRight
    }
}
