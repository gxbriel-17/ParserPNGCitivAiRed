import QtQuick
import QtQuick.Controls.Basic
import ".."

ProgressBar {
    id: control
    implicitHeight: 8

    background: Rectangle {
        implicitHeight: 8
        radius: 4
        color: Theme.surfaceSecondary
    }

    contentItem: Item {
        implicitHeight: 8
        Rectangle {
            width: control.indeterminate ? parent.width * 0.35 : control.visualPosition * parent.width
            height: parent.height
            radius: 4
            color: Theme.accent
            x: control.indeterminate ? pulseX : 0

            property real pulseX: 0
            SequentialAnimation on pulseX {
                running: control.indeterminate && control.visible
                loops: Animation.Infinite
                NumberAnimation { from: 0; to: Math.max(0, control.width * 0.65); duration: 900; easing.type: Easing.InOutSine }
                NumberAnimation { from: Math.max(0, control.width * 0.65); to: 0; duration: 900; easing.type: Easing.InOutSine }
            }

            Behavior on width { NumberAnimation { duration: Theme.animFast } }
        }
    }
}
