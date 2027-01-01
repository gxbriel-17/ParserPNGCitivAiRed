import QtQuick
import QtQuick.Layouts
import ".."

Rectangle {
    id: item
    property string label: ""
    property string badge: ""
    property string iconGlyph: "•"
    property bool active: false
    property bool compact: false
    signal clicked()

    implicitHeight: 40
    Layout.fillWidth: true
    radius: Theme.r12
    color: active ? Theme.accentSoft : (mouse.containsMouse ? Theme.surfaceHover : "transparent")

    Behavior on color { ColorAnimation { duration: Theme.animFast } }

    RowLayout {
        anchors.fill: parent
        anchors.leftMargin: Theme.sp12
        anchors.rightMargin: Theme.sp12
        spacing: Theme.sp12

        Text {
            text: item.iconGlyph
            font.family: Theme.fontFamily
            font.pixelSize: 15
            color: item.active ? Theme.accent : Theme.textSecondary
            Layout.preferredWidth: 18
            horizontalAlignment: Text.AlignHCenter
        }

        Text {
            visible: !item.compact
            text: item.label
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fontBody
            font.weight: item.active ? Font.DemiBold : Font.Medium
            color: item.active ? Theme.accent : Theme.textPrimary
            Layout.fillWidth: true
            elide: Text.ElideRight
        }

        Rectangle {
            visible: !item.compact && item.badge.length > 0
            color: item.active ? Theme.accent : Theme.surfaceSecondary
            radius: 10
            implicitWidth: badgeTxt.implicitWidth + 12
            implicitHeight: 20
            Text {
                id: badgeTxt
                anchors.centerIn: parent
                text: item.badge
                font.family: Theme.fontFamily
                font.pixelSize: 11
                font.weight: Font.DemiBold
                color: item.active ? "#FFFFFF" : Theme.textSecondary
            }
        }
    }

    MouseArea {
        id: mouse
        anchors.fill: parent
        hoverEnabled: true
        cursorShape: Qt.PointingHandCursor
        onClicked: item.clicked()
    }
}
