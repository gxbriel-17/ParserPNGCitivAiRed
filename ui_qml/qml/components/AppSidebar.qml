import QtQuick
import QtQuick.Layouts
import ".."

Rectangle {
    id: sidebar
    property int currentIndex: 0
    property bool compact: false
    property var items: []
    signal navigate(int index)

    color: Theme.sidebarBg
    border.width: 1
    border.color: Theme.sidebarBorder
    implicitWidth: compact ? 64 : 192

    Behavior on implicitWidth { NumberAnimation { duration: Theme.animNormal; easing.type: Easing.OutCubic } }
    Behavior on color { ColorAnimation { duration: Theme.animNormal } }

    ColumnLayout {
        anchors.fill: parent
        anchors.margins: Theme.sp12
        spacing: Theme.sp4

        Item {
            Layout.fillWidth: true
            implicitHeight: 42
            RowLayout {
                anchors.fill: parent
                anchors.leftMargin: Theme.sp8
                spacing: Theme.sp8
                Rectangle {
                    width: 28
                    height: 28
                    radius: Theme.r8
                    color: Theme.accent
                    Text {
                        anchors.centerIn: parent
                        text: "C"
                        color: "#FFFFFF"
                        font.family: Theme.fontFamily
                        font.pixelSize: 14
                        font.bold: true
                    }
                }
                Text {
                    visible: !sidebar.compact
                    text: "Civitai Parser"
                    font.family: Theme.fontFamily
                    font.pixelSize: 15
                    font.weight: Font.DemiBold
                    color: Theme.sidebarText
                    Layout.fillWidth: true
                    elide: Text.ElideRight
                }
            }
        }

        Rectangle {
            Layout.fillWidth: true
            height: 1
            color: Theme.sidebarBorder
            Layout.bottomMargin: Theme.sp4
        }

        Text {
            visible: !sidebar.compact
            text: "РАБОЧЕЕ ПРОСТРАНСТВО"
            font.family: Theme.fontFamily
            font.pixelSize: 10
            font.weight: Font.DemiBold
            font.letterSpacing: 0.8
            color: Theme.sidebarMuted
            Layout.leftMargin: Theme.sp12
            Layout.topMargin: Theme.sp4
            Layout.bottomMargin: Theme.sp4
        }

        Repeater {
            model: sidebar.items
            delegate: AppNavItem {
                label: modelData.label
                iconGlyph: modelData.icon
                badge: modelData.badge || ""
                shortcutHint: modelData.shortcut || ""
                compact: sidebar.compact
                active: sidebar.currentIndex === index
                onClicked: sidebar.navigate(index)
            }
        }

        Item { Layout.fillHeight: true }

        Rectangle {
            visible: !sidebar.compact
            Layout.fillWidth: true
            radius: Theme.r12
            color: Theme.sidebarHover
            border.width: 1
            border.color: Theme.sidebarBorder
            implicitHeight: 48
            ColumnLayout {
                anchors.fill: parent
                anchors.margins: Theme.sp8
                spacing: 1
                Text {
                    text: "Локальный режим"
                    font.family: Theme.fontFamily
                    font.pixelSize: 12
                    font.weight: Font.DemiBold
                    color: Theme.sidebarText
                }
                Text {
                    text: "Qt Quick · Windows"
                    font.family: Theme.fontFamily
                    font.pixelSize: 11
                    color: Theme.sidebarMuted
                }
            }
        }
    }
}
