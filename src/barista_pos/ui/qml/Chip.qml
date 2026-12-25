import QtQuick
import QtQuick.Controls
import "."

Button {
    id: chip
    property bool current: false
    property int align: Text.AlignHCenter
    property color rest: Theme.surface
    implicitHeight: Theme.control
    leftPadding: 18; rightPadding: 18
    focusPolicy: Qt.TabFocus
    contentItem: Label {
        text: chip.text
        font.weight: Font.Medium
        color: chip.current ? Theme.page : Theme.ink
        horizontalAlignment: chip.align
        verticalAlignment: Text.AlignVCenter
    }
    background: Rectangle {
        radius: height / 2
        color: chip.current ? Theme.ink : chip.down ? Theme.pressed : chip.rest
        border.width: chip.visualFocus ? 2 : 0; border.color: Theme.accent
    }
}
