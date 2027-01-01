import QtQuick
import QtQuick.Controls.Basic
import ".."

Button {
    id: control
    property string variant: "secondary" // "primary" | "secondary" | "ghost" | "danger"
    property bool large: false
    property string tooltipText: ""
    property string shortcutHint: ""

    implicitHeight: large ? Theme.btnHeightLg : Theme.btnHeight
    implicitWidth: Math.max(88, contentItem.implicitWidth + Theme.sp24)
    font.family: Theme.fontFamily
    font.pixelSize: Theme.fontBody
    font.weight: variant === "primary" ? Font.DemiBold : Font.Medium
    hoverEnabled: true
    scale: control.down ? 0.98 : 1.0

    Behavior on scale { NumberAnimation { duration: 90; easing.type: Easing.OutCubic } }

    HoverHandler {
        cursorShape: control.enabled ? Qt.PointingHandCursor : Qt.ArrowCursor
    }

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
            if (control.down) return Theme.surfaceHover
            if (control.hovered) return Theme.surfaceHover
            return Theme.surfaceSecondary
        }
        border.width: control.activeFocus ? 2 : (control.variant === "secondary" ? 1 : 0)
        border.color: control.activeFocus ? Theme.borderFocus : (control.hovered ? Theme.borderHover : Theme.border)

        Behavior on color {
            ColorAnimation { duration: Theme.animFast }
        }
        Behavior on border.color {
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

    AppTooltip {
        visible: control.hovered && control.tooltipText.length > 0
        text: control.tooltipText
        shortcut: control.shortcutHint
    }
}
