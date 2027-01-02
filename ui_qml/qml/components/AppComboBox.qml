import QtQuick
import QtQuick.Controls.Basic
import ".."

ComboBox {
    id: control
    property string tooltipText: ""
    implicitHeight: Theme.inputHeight
    font.family: Theme.fontFamily
    font.pixelSize: Theme.fontBody
    hoverEnabled: true
    AppTooltip {
        visible: control.hovered && !control.popup.visible && control.tooltipText.length > 0
        text: control.tooltipText
    }

    // Prevent accidental wheel changes while scrolling pages
    WheelHandler {
        acceptedDevices: PointerDevice.Mouse | PointerDevice.TouchPad
        onWheel: event => { event.accepted = false }
    }

    HoverHandler {
        cursorShape: control.enabled ? Qt.PointingHandCursor : Qt.ArrowCursor
    }

    background: Rectangle {
        radius: Theme.r12
        color: control.hovered ? Theme.surfaceHover : Theme.inputBg
        border.width: control.activeFocus ? 2 : 1
        border.color: control.activeFocus ? Theme.borderFocus : (control.hovered ? Theme.inputBorderHover : Theme.inputBorder)
        Behavior on color { ColorAnimation { duration: Theme.animFast } }
        Behavior on border.color { ColorAnimation { duration: Theme.animFast } }
    }

    contentItem: Text {
        leftPadding: Theme.sp12
        rightPadding: Theme.sp24
        text: control.displayText
        font: control.font
        color: control.enabled ? Theme.textPrimary : Theme.textSecondary
        verticalAlignment: Text.AlignVCenter
        elide: Text.ElideRight
    }

    indicator: Text {
        x: control.width - width - Theme.sp12
        y: (control.height - height) / 2
        text: "▾"
        font.family: Theme.fontFamily
        font.pixelSize: 13
        color: Theme.textSecondary
    }

    delegate: ItemDelegate {
        width: control.width
        height: 34
        highlighted: control.highlightedIndex === index
        contentItem: Text {
            text: control.textRole ? (Array.isArray(control.model) ? modelData : model[control.textRole]) : modelData
            color: highlighted ? "#FFFFFF" : Theme.textPrimary
            font: control.font
            elide: Text.ElideRight
            verticalAlignment: Text.AlignVCenter
        }
        background: Rectangle {
            radius: Theme.r8
            color: highlighted ? Theme.accent : "transparent"
        }
    }

    popup: Popup {
        y: control.height + 4
        width: control.width
        implicitHeight: Math.min(contentItem.implicitHeight + Theme.sp8, 280)
        padding: Theme.sp4

        contentItem: ListView {
            clip: true
            implicitHeight: contentHeight
            model: control.popup.visible ? control.delegateModel : null
            currentIndex: control.highlightedIndex
            ScrollIndicator.vertical: ScrollIndicator { }
        }

        background: Rectangle {
            radius: Theme.r12
            color: Theme.surface
            border.width: 1
            border.color: Theme.border
        }
    }
}
