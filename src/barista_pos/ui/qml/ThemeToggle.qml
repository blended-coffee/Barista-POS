import QtQuick
import QtQuick.Controls
import QtQuick.Shapes
import "."

// Sun or moon. The same width in both modes, so nothing beside it moves.
PosButton {
    id: toggle
    plain: true
    implicitWidth: Theme.control
    leftPadding: 0; rightPadding: 0
    Accessible.name: Theme.dark ? "Switch to light" : "Switch to dark"
    onClicked: backend.toggleDark()
    contentItem: Item {
        component Icon: Item {
            property bool on
            anchors.centerIn: parent
            width: 20; height: 20
            opacity: on ? 1 : 0
            rotation: on ? 0 : -60
            Behavior on opacity { NumberAnimation { duration: Theme.fade } }
            Behavior on rotation { NumberAnimation { duration: Theme.fade; easing.type: Easing.OutCubic } }
        }
        Icon {
            on: Theme.dark
            Rectangle { anchors.centerIn: parent; width: 9; height: 9; radius: 4.5; color: Theme.ink }
            Repeater {
                model: 8
                Rectangle {
                    required property int index
                    x: 9; y: 0; width: 2; height: 3.5; radius: 1
                    color: Theme.ink; antialiasing: true
                    transform: Rotation { origin.x: 1; origin.y: 10; angle: index * 45 }
                }
            }
        }
        Icon {
            on: !Theme.dark
            Shape {
                anchors.fill: parent
                preferredRendererType: Shape.CurveRenderer
                ShapePath {
                    strokeWidth: -1; fillColor: Theme.ink
                    PathSvg { path: "M 17.5 12.6 A 8 8 0 1 1 8.2 2.6 A 6.6 6.6 0 0 0 17.5 12.6 Z" }
                }
            }
        }
    }
}
