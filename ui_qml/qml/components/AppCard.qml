import QtQuick
import QtQuick.Layouts
import ".."

Rectangle {
    id: card
    default property alias content: innerColumn.data
    property int cardPadding: Theme.sp16
    property bool hoverEffect: true

    radius: Theme.r16
    color: Theme.surface
    border.width: 1
    border.color: (card.hoverEffect && cardHover.hovered) ? Theme.borderHover : Theme.border
    implicitHeight: innerColumn.implicitHeight + cardPadding * 2

    Behavior on color { ColorAnimation { duration: Theme.animNormal } }
    Behavior on border.color { ColorAnimation { duration: Theme.animFast } }

    HoverHandler {
        id: cardHover
    }

    ColumnLayout {
        id: innerColumn
        anchors.fill: parent
        anchors.margins: card.cardPadding
        spacing: Theme.sp12
    }
}
