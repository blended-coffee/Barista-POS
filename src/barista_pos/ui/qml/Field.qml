import QtQuick
import QtQuick.Controls
import "."

TextField {
    id: control
    implicitHeight: Theme.control
    leftPadding: 16
    rightPadding: 16
    color: Theme.ink
    placeholderTextColor: Theme.muted
    selectionColor: Theme.accent
    selectedTextColor: Theme.accentInk
    font.pixelSize: Theme.body
    background: Rectangle {
        radius: 12
        color: Theme.raised
        border.width: control.activeFocus ? 2 : 0
        border.color: Theme.accent
    }
}
