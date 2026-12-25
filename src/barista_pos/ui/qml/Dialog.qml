import QtQuick
import QtQuick.Controls
import "."

Popup {
    parent: Overlay.overlay
    anchors.centerIn: parent
    width: 420; padding: 24
    modal: true; focus: true
    closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutside
    Overlay.modal: Rectangle { color: Theme.scrim }
    background: Rectangle { radius: 20; color: Theme.surface }
}
