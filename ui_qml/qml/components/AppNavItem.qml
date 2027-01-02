import QtQuick
import QtQuick.Layouts
import ".."

Rectangle {
    id: item
    property string label: ""
    property string badge: ""
    property string iconGlyph: "•"
    property string shortcutHint: ""
    property bool active: false
    property bool compact: false
    signal clicked()
    activeFocusOnTab: true
    Accessible.role: Accessible.Button
    Accessible.name: item.label
    Keys.onReturnPressed: item.clicked()
    Keys.onEnterPressed: item.clicked()
    Keys.onSpacePressed: item.clicked()

    implicitHeight: 40
    Layout.fillWidth: true
    radius: Theme.r12
    color: active ? Theme.sidebarActiveBg : (mouse.containsMouse ? Theme.sidebarHover : "transparent")
    border.width: activeFocus ? 2 : 0
    border.color: Theme.accent

    Behavior on color { ColorAnimation { duration: Theme.animFast } }

    Rectangle {
        visible: item.active
        width: 3
        height: 20
        radius: 2
        color: Theme.accent
        anchors.left: parent.left
        anchors.leftMargin: 4
        anchors.verticalCenter: parent.verticalCenter
    }

    RowLayout {
        anchors.fill: parent
        anchors.leftMargin: Theme.sp12
        anchors.rightMargin: Theme.sp12
        spacing: Theme.sp12

        Text {
            text: item.iconGlyph
            font.family: Theme.fontFamily
            font.pixelSize: 15
            color: item.active ? Theme.sidebarActiveText : Theme.sidebarMuted
            Layout.preferredWidth: 18
            horizontalAlignment: Text.AlignHCenter
        }

        Text {
            visible: !item.compact
            text: item.label
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fontBody
            font.weight: item.active ? Font.DemiBold : Font.Medium
            color: item.active ? Theme.sidebarActiveText : Theme.sidebarText
            Layout.fillWidth: true
            elide: Text.ElideRight
        }

        Rectangle {
            visible: !item.compact && item.badge.length > 0
            color: item.active ? Theme.accent : Theme.sidebarHover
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
                color: Theme.sidebarActiveText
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

    AppTooltip {
        visible: mouse.containsMouse
        text: item.label
        shortcut: item.shortcutHint
    }
}
