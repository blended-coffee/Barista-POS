import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "."

RowLayout {
    id: screen
    property string area: ""
    readonly property var shown: backend.floor.tables.filter(t => area === "" || t.area === area)
    signal openData()
    spacing: 0

    ColumnLayout {
        Layout.fillWidth: true
        Layout.fillHeight: true
        Layout.margins: 20
        Layout.topMargin: 4
        spacing: Theme.gap

        Row {
            spacing: 8
            visible: backend.floor.areas.length > 1
            Repeater {
                model: [""].concat(backend.floor.areas)
                Chip {
                    required property string modelData
                    text: modelData || "All"
                    current: screen.area === modelData
                    onClicked: screen.area = modelData
                }
            }
        }
        GridView {
            id: grid
            Layout.fillWidth: true
            Layout.fillHeight: true
            Layout.rightMargin: -12
            readonly property int columns: Math.max(2, Math.floor(width / 205))
            cellWidth: Math.floor(width / columns)
            cellHeight: 162
            clip: true
            model: screen.shown
            boundsBehavior: Flickable.StopAtBounds
            ScrollBar.vertical: ScrollBar { policy: ScrollBar.AsNeeded }
            delegate: Item {
                id: cell
                required property var modelData
                width: grid.cellWidth; height: grid.cellHeight
                AbstractButton {
                    id: tile
                    anchors.fill: parent
                    anchors.rightMargin: 12
                    anchors.bottomMargin: 12
                    focusPolicy: Qt.TabFocus
                    Accessible.name: "Table " + cell.modelData.name + (cell.modelData.open ? ", occupied" : ", free")
                    onClicked: backend.floor.openTable(cell.modelData.id)
                    background: Rectangle {
                        radius: Theme.radius
                        color: tile.down ? Theme.pressed : cell.modelData.open ? Theme.occupied : Theme.surface
                        border.width: tile.visualFocus ? 2 : 0; border.color: Theme.accent
                    }
                    contentItem: Item {
                        Label { x: 16; y: 14; width: parent.width - 90; text: cell.modelData.name; font.pixelSize: 24; font.weight: Font.Bold }
                        Label {
                            anchors.right: parent.right; anchors.rightMargin: 16; y: 20
                            text: cell.modelData.open ? cell.modelData.time : cell.modelData.seats + " seats"
                            color: cell.modelData.open ? Theme.ink : Theme.muted
                            font.pixelSize: cell.modelData.open ? Theme.body : Theme.small
                        }
                        Label {
                            x: 16; y: 50; width: parent.width - 32
                            text: cell.modelData.open ? cell.modelData.server || "No server" : "Free"
                            color: cell.modelData.open ? Theme.ink : Theme.muted
                        }
                        Label {
                            x: 16; y: 76; width: parent.width - 32
                            visible: cell.modelData.open && cell.modelData.unsent
                            text: "Not sent to kitchen"
                            color: Theme.warn; font.pixelSize: Theme.small; font.weight: Font.Medium
                        }
                        Label {
                            x: 16; anchors.bottom: parent.bottom; anchors.bottomMargin: 14
                            visible: cell.modelData.open
                            text: cell.modelData.total || ""
                            font.pixelSize: 19; font.weight: Font.DemiBold
                        }
                    }
                }
            }
            ColumnLayout {
                anchors.centerIn: parent
                visible: grid.count === 0
                spacing: 12
                Label { Layout.alignment: Qt.AlignHCenter; text: "No tables yet"; font.pixelSize: Theme.title; font.weight: Font.DemiBold }
                Label { Layout.alignment: Qt.AlignHCenter; text: "Add an area, then its tables."; color: Theme.muted }
                PosButton { Layout.alignment: Qt.AlignHCenter; primary: true; text: "Add tables"; onClicked: screen.openData() }
            }
        }
    }

    Rectangle {
        Layout.preferredWidth: 400
        Layout.fillHeight: true
        color: Theme.surface
        ColumnLayout {
            anchors.fill: parent
            anchors.margins: 20
            spacing: 12
            Label { text: "To Go"; font.pixelSize: Theme.title; font.weight: Font.DemiBold }
            ListView {
                id: list
                Layout.fillWidth: true
                Layout.fillHeight: true
                clip: true; spacing: 8
                model: backend.floor.toGo
                boundsBehavior: Flickable.StopAtBounds
                delegate: AbstractButton {
                    id: row
                    required property var modelData
                    width: ListView.view.width
                    height: 76
                    focusPolicy: Qt.TabFocus
                    Accessible.name: modelData.title + ", " + modelData.total
                    onClicked: backend.floor.openOrder(modelData.orderId)
                    background: Rectangle {
                        radius: Theme.radius; color: row.down ? Theme.pressed : Theme.raised
                        border.width: row.visualFocus ? 2 : 0; border.color: Theme.accent
                    }
                    contentItem: Item {
                        Label { x: 16; y: 14; width: parent.width - 150; text: row.modelData.title; font.weight: Font.DemiBold; font.pixelSize: 17 }
                        Label {
                            x: 16; y: 42; width: parent.width - 150; font.pixelSize: Theme.small
                            text: row.modelData.unsent ? "Not sent to kitchen" : row.modelData.server
                            color: row.modelData.unsent ? Theme.warn : Theme.muted
                        }
                        Label { anchors.right: parent.right; anchors.rightMargin: 16; y: 14; text: row.modelData.total; font.weight: Font.DemiBold; font.pixelSize: 17 }
                        Label { anchors.right: parent.right; anchors.rightMargin: 16; y: 42; text: row.modelData.time; color: Theme.muted; font.pixelSize: Theme.small }
                    }
                }
                Label { anchors.centerIn: parent; visible: list.count === 0; text: "No To Go orders open"; color: Theme.muted }
            }
            PosButton { Layout.fillWidth: true; implicitHeight: 64; primary: true; text: "New To Go"; font.pixelSize: Theme.title; font.weight: Font.DemiBold; onClicked: backend.floor.newToGo() }
        }
    }
}
