import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "."

ColumnLayout {
    id: header
    readonly property var order: backend.floor.current
    spacing: 10

    RowLayout {
        Layout.fillWidth: true
        Rectangle {
            implicitWidth: types.width + 8; implicitHeight: Theme.control + 8
            radius: height / 2
            color: Theme.raised
            Row {
                id: types
                x: 4; y: 4
                Chip { text: "Dine in"; rest: "transparent"; current: header.order.dineIn; onClicked: if (!header.order.dineIn) tablePicker.open() }
                Chip { text: "To Go"; rest: "transparent"; current: !header.order.dineIn; onClicked: if (header.order.dineIn) backend.floor.setToGo() }
            }
        }
        Item { Layout.fillWidth: true }
        PosButton {
            text: "Cancel order"; plain: true; leftPadding: 10; rightPadding: 10
            onClicked: backend.totals.empty ? backend.floor.cancelOrder()
                : confirm.ask("Cancel this whole order?", "Cancel order", () => backend.floor.cancelOrder())
        }
    }
    RowLayout {
        Layout.fillWidth: true
        spacing: 8
        PosButton {
            visible: header.order.dineIn
            Layout.fillWidth: true; Layout.preferredWidth: 1
            text: "Table " + header.order.table
            onClicked: tablePicker.open()
        }
        Field {
            visible: !header.order.dineIn
            Layout.fillWidth: true; Layout.preferredWidth: 1
            placeholderText: "Customer name"
            text: header.order.customer
            onEditingFinished: if (text !== header.order.customer) backend.floor.setCustomer(text)
        }
        PosButton {
            Layout.fillWidth: true; Layout.preferredWidth: 1
            text: header.order.server ? "Server " + header.order.server : "Choose server"
            onClicked: serverPicker.open()
        }
    }
    ConfirmDialog { id: confirm }
    ChoiceDialog {
        id: tablePicker
        heading: header.order.dineIn ? "Move to which table?" : "Which table?"
        options: backend.floor.freeTables
        emptyText: "No free tables."
        onChosen: id => backend.floor.moveTo(id)
    }
    ChoiceDialog {
        id: serverPicker
        heading: "Who is serving?"
        options: backend.floor.servers
        onChosen: id => backend.floor.setServer(id)
    }
}
