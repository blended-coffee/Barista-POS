import QtQuick
import QtQuick.Controls
import "."

Button {
    id: control
    property bool primary: false
    property bool plain: false

    implicitHeight: Theme.control
    leftPadding: 18
    rightPadding: 18
    font.pixelSize: Theme.body
    font.weight: Font.Medium
    focusPolicy: Qt.TabFocus
    opacity: enabled ? 1 : 0.45

    contentItem: Label {
        text: control.text
        font: control.font
        color: control.primary ? Theme.accentInk : Theme.ink
        horizontalAlignment: Text.AlignHCenter
        verticalAlignment: Text.AlignVCenter
    }
    background: Rectangle {
        radius: 12
        color: control.primary ? (control.down ? Theme.accentPressed : Theme.accent)
             : control.down ? Theme.pressed
             : control.plain && !control.hovered ? "transparent" : Theme.raised
        border.width: control.visualFocus ? 2 : 0
        border.color: control.primary ? Theme.ink : Theme.accent
        Behavior on color { ColorAnimation { duration: 90 } }
    }
}
