import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "."

RowLayout {
    id: screen
    property string group: ""
    signal openSetup()
    signal openData()
    signal pay()
    spacing: 0

    function focusSearch() { search.forceActiveFocus(); search.selectAll() }

    ColumnLayout {
        Layout.fillWidth: true
        Layout.fillHeight: true
        Layout.margins: 20
        Layout.topMargin: 4
        spacing: Theme.gap

        Field {
            id: search
            Layout.fillWidth: true
            implicitHeight: 52
            placeholderText: "Search items or scan a barcode"
            background: Rectangle {
                radius: Theme.radius; color: Theme.surface
                border.width: search.activeFocus ? 2 : 0; border.color: Theme.accent
            }
            onTextChanged: backend.search(text, screen.group)
            onAccepted: if (text.trim() !== "") {
                // One match: Enter adds it. Otherwise treat the text as a typed code.
                if (grid.count === 1) { backend.addItem(grid.itemAtIndex(0).itemCode); clear() }
                else if (grid.count === 0 && backend.addCode(text)) clear()
            }
            Connections {
                target: backend
                // A scan also types into this field; take those characters back out.
                function onScanned(code) { if (search.text.endsWith(code)) search.text = search.text.slice(0, -code.length) }
                function onCatalogChanged() { screen.group = ""; search.clear() }
            }
        }

        ListView {
            Layout.fillWidth: true
            implicitHeight: Theme.control
            orientation: ListView.Horizontal
            spacing: 8
            clip: true
            visible: backend.groups.length > 1
            model: [""].concat(backend.groups)
            boundsBehavior: Flickable.StopAtBounds
            delegate: Chip {
                required property string modelData
                text: modelData || "All"
                current: screen.group === modelData
                onClicked: { screen.group = modelData; backend.search(search.text, modelData) }
            }
        }

        Item {
            Layout.fillWidth: true
            Layout.fillHeight: true

            GridView {
                id: grid
                anchors.fill: parent
                anchors.rightMargin: -12
                readonly property int columns: Math.max(2, Math.floor(width / 205))
                cellWidth: Math.floor(width / columns)
                cellHeight: 206
                clip: true
                model: backend.items
                boundsBehavior: Flickable.StopAtBounds
                ScrollBar.vertical: ScrollBar { policy: ScrollBar.AsNeeded }
                delegate: Item {
                    id: cell
                    required property string itemCode
                    required property string name
                    required property string price
                    required property string image
                    width: grid.cellWidth
                    height: grid.cellHeight
                    ItemTile {
                        anchors.fill: parent
                        anchors.rightMargin: 12
                        anchors.bottomMargin: 12
                        itemName: cell.name
                        price: cell.price
                        picture: cell.image
                        onClicked: backend.addItem(cell.itemCode)
                    }
                }
            }
            ColumnLayout {
                anchors.centerIn: parent
                width: Math.min(parent.width, 420)
                visible: grid.count === 0
                spacing: 12
                Label {
                    Layout.fillWidth: true
                    horizontalAlignment: Text.AlignHCenter; wrapMode: Text.Wrap
                    font.pixelSize: Theme.title; font.weight: Font.DemiBold
                    text: backend.busy !== "" && !backend.hasCatalog ? "Getting your items"
                        : backend.hasCatalog ? "No matching items" : "No items yet"
                }
                Label {
                    Layout.fillWidth: true
                    horizontalAlignment: Text.AlignHCenter; wrapMode: Text.Wrap; color: Theme.muted
                    text: backend.busy !== "" && !backend.hasCatalog ? backend.busy
                        : backend.hasCatalog ? "Try another word, or choose All." : "Add items by hand, or connect to ERPNext to download them."
                }
                RowLayout {
                    Layout.alignment: Qt.AlignHCenter
                    visible: !backend.hasCatalog && backend.busy === ""
                    spacing: 10
                    PosButton { primary: true; text: "Add items"; onClicked: screen.openData() }
                    PosButton { text: "Connect to ERPNext"; onClicked: screen.openSetup() }
                }
            }
        }
        Label { text: backend.catalogInfo; color: Theme.muted; font.pixelSize: Theme.small }
    }

    CartPanel {
        Layout.preferredWidth: 400
        Layout.fillHeight: true
        onPay: screen.pay()
    }
}
