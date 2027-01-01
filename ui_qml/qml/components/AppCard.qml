import QtQuick
import QtQuick.Layouts
import ".."

Rectangle {
    id: card
    default property alias content: innerColumn.data
    property int cardPadding: Theme.sp16

    radius: Theme.r16
    color: Theme.surface
    border.width: 1
    border.color: Theme.border
    implicitHeight: innerColumn.implicitHeight + cardPadding * 2

    Behavior on color { ColorAnimation { duration: Theme.animNormal } }
    Behavior on border.color { ColorAnimation { duration: Theme.animNormal } }

    ColumnLayout {
        id: innerColumn
        anchors.fill: parent
        anchors.margins: card.cardPadding
        spacing: Theme.sp12
    }
}
