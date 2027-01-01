import QtQuick
import QtQuick.Layouts
import ".."

Rectangle {
    id: toast
    property string message: ""
    property string level: "info" // "info" | "success" | "warning" | "error"
    property bool shown: false

    function showToast(msg, kind) {
        message = msg
        level = kind || "info"
        shown = true
        hideTimer.restart()
    }

    visible: opacity > 0.01
    opacity: shown ? 1.0 : 0.0
    radius: Theme.r12
    color: {
        if (level === "success") return Theme.successSoft
        if (level === "warning") return Theme.warningSoft
        if (level === "error") return Theme.dangerSoft
        return Theme.surface
    }
    border.width: 1
    border.color: {
        if (level === "success") return Theme.success
        if (level === "warning") return Theme.warning
        if (level === "error") return Theme.danger
        return Theme.border
    }
    implicitWidth: Math.min(460, row.implicitWidth + Theme.sp24)
    implicitHeight: row.implicitHeight + Theme.sp16

    Behavior on opacity { NumberAnimation { duration: Theme.animNormal } }

    Timer {
        id: hideTimer
        interval: 3500
        onTriggered: toast.shown = false
    }

    RowLayout {
        id: row
        anchors.centerIn: parent
        spacing: Theme.sp8
        Text {
            text: toast.message
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fontBody
            color: Theme.textPrimary
            wrapMode: Text.WordWrap
            Layout.maximumWidth: 420
        }
    }
}
