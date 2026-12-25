import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "."

RowLayout {
    id: choice
    property string value
    signal picked(string key)
    spacing: 10
    Repeater {
        model: [
            { key: "retail", name: "Retail", note: "Scan or tap items, then pay." },
            { key: "hospitality", name: "Hospitality", note: "Tables, servers, Dine in and To Go." }
        ]
        AbstractButton {
            id: option
            required property var modelData
            readonly property bool current: choice.value === modelData.key
            Layout.fillWidth: true; Layout.preferredWidth: 1
            implicitHeight: 88
            focusPolicy: Qt.TabFocus
            text: modelData.name
            onClicked: choice.picked(modelData.key)
            background: Rectangle {
                radius: Theme.radius
                color: option.current ? Theme.occupied : Theme.raised
                border.width: option.current || option.visualFocus ? 2 : 0; border.color: Theme.accent
            }
            contentItem: Column {
                leftPadding: 18; topPadding: 20; spacing: 4
                Label { text: option.modelData.name; font.pixelSize: 17; font.weight: Font.DemiBold }
                Label { text: option.modelData.note; color: Theme.muted; font.pixelSize: Theme.small }
            }
        }
    }
}
