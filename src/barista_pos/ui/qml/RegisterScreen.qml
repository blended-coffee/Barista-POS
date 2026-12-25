import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "."

// The first screen, every time: the registers on this computer, or a way to create one. Nothing else is available until then.
Item {
    id: screen
    property string industry: "retail"
    property bool creating: false
    readonly property bool none: backend.registers.length === 0
    function create() {
        problem.text = backend.createRegister(name.text, code.text, industry, shop.text, symbol.text)
    }
    function begin() {
        problem.text = ""; name.text = ""; shop.text = ""; symbol.text = ""; industry = "retail"
        // Suggest the first free code.
        const used = backend.registers.map(r => r.code)
        let n = 1
        while (used.includes("REG" + n)) n++
        code.text = "REG" + n
        if (visible && creating) name.forceActiveFocus()
    }
    onVisibleChanged: if (visible) { creating = false; begin() }
    onCreatingChanged: begin()
    Component.onCompleted: begin()

    component Caption: Label { color: Theme.muted; font.pixelSize: Theme.small }

    Rectangle {
        visible: !screen.creating
        anchors.centerIn: parent
        width: 520
        height: chooser.height + 72
        radius: 20
        color: Theme.surface
        ColumnLayout {
            id: chooser
            x: 36; y: 36
            width: parent.width - 72
            spacing: 18
            Label { text: screen.none ? "No registers yet" : "Choose a register"; font.pixelSize: 28; font.weight: Font.Bold }
            Label {
                visible: screen.none
                Layout.fillWidth: true; wrapMode: Text.Wrap; color: Theme.muted
                text: "Create one to start selling. It holds this till's setup and is saved on this computer."
            }
            ListView {
                visible: !screen.none
                Layout.fillWidth: true
                implicitHeight: Math.min(contentHeight, 420)
                clip: true; spacing: 8
                model: backend.registers
                boundsBehavior: Flickable.StopAtBounds
                ScrollBar.vertical: ScrollBar { policy: ScrollBar.AsNeeded }
                delegate: AbstractButton {
                    id: row
                    required property var modelData
                    width: ListView.view.width
                    height: 76
                    focusPolicy: Qt.TabFocus
                    text: modelData.name
                    onClicked: backend.selectRegister(modelData.id)
                    background: Rectangle {
                        radius: Theme.radius; color: row.down ? Theme.pressed : Theme.raised
                        border.width: row.visualFocus ? 2 : 0; border.color: Theme.accent
                    }
                    contentItem: Item {
                        Label { x: 18; y: 15; width: parent.width - 140; text: row.modelData.name; font.pixelSize: 17; font.weight: Font.DemiBold }
                        Label { x: 18; y: 42; text: row.modelData.note; color: Theme.muted; font.pixelSize: Theme.small }
                        Label { anchors.right: parent.right; anchors.rightMargin: 18; anchors.verticalCenter: parent.verticalCenter; text: row.modelData.code; color: Theme.muted }
                    }
                }
            }
            PosButton {
                Layout.fillWidth: true
                implicitHeight: screen.none ? 60 : Theme.control
                primary: screen.none; plain: !screen.none
                text: screen.none ? "Create register" : "Create another register"
                onClicked: screen.creating = true
            }
        }
    }

    Rectangle {
        visible: screen.creating
        anchors.centerIn: parent
        width: 640
        height: form.height + 72
        radius: 20
        color: Theme.surface
        ColumnLayout {
            id: form
            x: 36; y: 36
            width: parent.width - 72
            spacing: 18

            ColumnLayout {
                spacing: 6
                Label { text: "Create a register"; font.pixelSize: 28; font.weight: Font.Bold }
                Label {
                    Layout.fillWidth: true; wrapMode: Text.Wrap; color: Theme.muted
                    text: "It holds the setup for this till and is saved on this computer. You can change it later in Setup."
                }
            }
            RowLayout {
                Layout.fillWidth: true
                spacing: 10
                ColumnLayout {
                    Layout.fillWidth: true
                    Caption { text: "Register name" }
                    Field { id: name; Layout.fillWidth: true; placeholderText: "Front counter"; onAccepted: code.forceActiveFocus() }
                }
                ColumnLayout {
                    Layout.preferredWidth: 180; Layout.fillWidth: false
                    Caption { text: "Code" }
                    Field { id: code; Layout.fillWidth: true; onAccepted: screen.create() }
                }
            }
            Label {
                Layout.fillWidth: true; Layout.topMargin: -8; wrapMode: Text.Wrap; color: Theme.muted; font.pixelSize: Theme.small
                text: "The code starts every receipt number. Give each register in your shop a different one."
            }
            ColumnLayout {
                Layout.fillWidth: true
                Caption { text: "Industry" }
                IndustryChoice { Layout.fillWidth: true; value: screen.industry; onPicked: key => screen.industry = key }
            }
            RowLayout {
                Layout.fillWidth: true
                spacing: 10
                ColumnLayout {
                    Layout.fillWidth: true
                    Caption { text: "Shop name (optional)" }
                    Field { id: shop; Layout.fillWidth: true; onAccepted: screen.create() }
                }
                ColumnLayout {
                    Layout.preferredWidth: 180; Layout.fillWidth: false
                    Caption { text: "Currency symbol (optional)" }
                    Field { id: symbol; Layout.fillWidth: true; placeholderText: "₱"; onAccepted: screen.create() }
                }
            }
            Label { id: problem; visible: text !== ""; color: Theme.bad; Layout.fillWidth: true; wrapMode: Text.Wrap }
            PosButton {
                Layout.fillWidth: true
                implicitHeight: 60
                primary: true
                text: "Create register"
                font.pixelSize: 17; font.weight: Font.DemiBold
                onClicked: screen.create()
            }
            PosButton { Layout.fillWidth: true; Layout.topMargin: -8; plain: true; text: "Back"; onClicked: screen.creating = false }
        }
    }
}
