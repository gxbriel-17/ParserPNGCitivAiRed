import QtQuick
import QtQuick.Controls.Basic
import ".."

ProgressBar {
    id: control
    implicitHeight: 12

    background: Rectangle {
        implicitHeight: 12
        radius: 6
        color: Theme.surfaceSecondary
        border.width: 1
        border.color: Theme.inputBorder
    }

    contentItem: Item {
        implicitHeight: 12
        clip: true

        Rectangle {
            width: control.indeterminate ? Math.max(48, parent.width * 0.28) : Math.max(control.visualPosition > 0 ? 8 : 0, control.visualPosition * parent.width)
            height: parent.height
            radius: 6
            color: Theme.accent
            x: control.indeterminate ? pulseX : 0

            property real pulseX: 0
            SequentialAnimation on pulseX {
                running: control.indeterminate && control.visible
                loops: Animation.Infinite
                NumberAnimation { from: 0; to: Math.max(0, control.width * 0.72); duration: 950; easing.type: Easing.InOutSine }
                NumberAnimation { from: Math.max(0, control.width * 0.72); to: 0; duration: 950; easing.type: Easing.InOutSine }
            }

            Behavior on width { NumberAnimation { duration: Theme.animFast } }
        }
    }
}
