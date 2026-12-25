import QtQuick
import QtQuick.Controls
import "."

AbstractButton {
    id: tile
    property string itemName
    property string price
    property string picture

    focusPolicy: Qt.TabFocus
    Accessible.name: itemName + ", " + price
    scale: down ? 0.97 : 1
    Behavior on scale { NumberAnimation { duration: 90 } }

    background: Rectangle {
        radius: Theme.radius
        color: tile.down ? Theme.pressed : Theme.surface
        border.width: tile.visualFocus ? 2 : 0
        border.color: Theme.accent
    }
    contentItem: Item {
        // Rounded picture: the image is painted, then its corners are covered by the tile colour.
        Item {
            id: frame
            visible: tile.picture !== ""
            x: 8; y: 8
            width: parent.width - 16
            height: parent.height - 86
            Image {
                id: img
                anchors.fill: parent
                source: tile.picture
                asynchronous: true
                fillMode: Image.PreserveAspectCrop
                sourceSize.width: 480
                clip: true
                opacity: Theme.picture
            }
            Rectangle {
                anchors.fill: parent
                anchors.margins: -6
                radius: 15
                color: "transparent"
                border.width: 6
                border.color: tile.down ? Theme.pressed : Theme.surface
            }
        }
        Label {
            x: 16
            y: frame.visible ? parent.height - 70 : 16
            width: parent.width - 32
            text: tile.itemName
            font.pixelSize: frame.visible ? Theme.body : 19
            font.weight: Font.Medium
            wrapMode: Text.Wrap
            maximumLineCount: frame.visible ? 1 : 4
        }
        Label {
            x: 16
            width: parent.width - 32
            anchors.bottom: parent.bottom
            anchors.bottomMargin: 16
            text: tile.price
            font.pixelSize: 17
            font.weight: Font.DemiBold
        }
    }
}
