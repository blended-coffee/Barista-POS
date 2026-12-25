import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "."

// Choose a printer from those on this computer, or give a network address. Used for receipts and the kitchen.
ColumnLayout {
    id: printer
    property string kind
    property string target
    property int paper
    signal changed(string kind, string target, int paper)
    signal test()
    readonly property bool on: kind !== ""
    readonly property bool office: on && paper === 0
    readonly property bool missing: (kind === "system" || kind === "device") && target !== ""
        && !backend.printers.some(p => p.kind === kind && p.target === target)
    spacing: 8

    component Choice: AbstractButton {
        id: choice
        property string note
        property bool current
        Layout.fillWidth: true
        implicitHeight: 52
        focusPolicy: Qt.TabFocus
        Accessible.name: text
        background: Rectangle {
            radius: 12
            color: choice.down ? Theme.pressed : choice.current ? Theme.occupied : Theme.raised
            border.width: choice.current || choice.visualFocus ? 2 : 0; border.color: Theme.accent
        }
        contentItem: RowLayout {
            spacing: 12
            Label { Layout.leftMargin: 16; Layout.fillWidth: true; text: choice.text; font.weight: Font.Medium }
            Label { Layout.rightMargin: 16; text: choice.note; color: Theme.muted; font.pixelSize: Theme.small }
        }
    }

    RowLayout {
        Layout.fillWidth: true
        Label {
            Layout.fillWidth: true; color: Theme.muted; font.pixelSize: Theme.small
            text: backend.findingPrinters ? "Looking for printers" : "Printers on this computer: " + backend.printers.length
        }
        PosButton { plain: true; text: "Look again"; enabled: !backend.findingPrinters; onClicked: backend.findPrinters() }
    }
    Choice { text: "No printer"; current: !printer.on; onClicked: printer.changed("", printer.target, printer.paper) }
    Repeater {
        model: backend.printers
        Choice {
            required property var modelData
            text: modelData.name; note: modelData.note
            current: printer.kind === modelData.kind && printer.target === modelData.target
            // A newly chosen printer starts with the paper it most likely takes.
            onClicked: if (!current) printer.changed(modelData.kind, modelData.target, modelData.office ? 0 : printer.paper || 42)
        }
    }
    Choice { visible: printer.missing; text: printer.target; note: backend.findingPrinters ? "" : "Not found"; current: true }
    Choice {
        text: "Network printer by address"
        current: printer.kind === "network"
        onClicked: { if (!current) printer.changed("network", "", printer.paper); address.forceActiveFocus() }
    }
    Field {
        id: address
        visible: printer.kind === "network"
        Layout.fillWidth: true
        text: printer.kind === "network" ? printer.target : ""
        placeholderText: "192.168.1.50"
        onEditingFinished: if (printer.kind === "network") printer.changed("network", text, printer.paper)
    }
    RowLayout {
        visible: printer.on
        Layout.fillWidth: true
        spacing: 8
        Chip { text: "80 mm paper"; rest: Theme.raised; current: printer.paper === 42; onClicked: printer.changed(printer.kind, printer.target, 42) }
        Chip { text: "58 mm paper"; rest: Theme.raised; current: printer.paper === 32; onClicked: printer.changed(printer.kind, printer.target, 32) }
        Chip { visible: printer.kind === "system"; text: "Office printer"; rest: Theme.raised; current: printer.paper === 0; onClicked: printer.changed(printer.kind, printer.target, 0) }
        Item { Layout.fillWidth: true }
        PosButton { text: "Print test"; enabled: printer.target !== "" || address.text !== ""; onClicked: { if (printer.kind === "network") printer.changed("network", address.text, printer.paper); printer.test() } }
    }
    Label {
        visible: printer.on
        Layout.fillWidth: true; wrapMode: Text.Wrap; color: Theme.muted; font.pixelSize: Theme.small
        text: printer.office ? "Prints each ticket on a full sheet, such as A4. An office printer can't open a cash drawer."
            : printer.kind === "system" ? "For a receipt printer (ESC/POS). For an inkjet or laser printer, choose Office printer."
            : "For a receipt printer (ESC/POS). An inkjet or laser printer must be installed on this computer first."
    }
}
