import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "."

Rectangle {
    id: panel
    readonly property bool hospitality: backend.setup.industry === "hospitality"
    signal pay()
    color: Theme.surface

    ColumnLayout {
        anchors.fill: parent
        anchors.margins: 20
        spacing: 0

        OrderHeader { Layout.fillWidth: true; visible: panel.hospitality }
        RowLayout {
            Layout.fillWidth: true
            visible: !panel.hospitality
            ColumnLayout {
                spacing: 2
                Label { text: backend.customer; font.pixelSize: Theme.title; font.weight: Font.DemiBold; Layout.fillWidth: true }
                Label {
                    text: backend.totals.empty ? "New sale" : backend.totals.count + (backend.totals.count === "1" ? " item" : " items")
                    color: Theme.muted; font.pixelSize: Theme.small
                }
            }
            PosButton { text: "Clear"; plain: true; visible: !backend.totals.empty; onClicked: backend.clearCart() }
        }

        Item {
            Layout.fillWidth: true
            Layout.fillHeight: true
            Layout.topMargin: 12

            Label {
                anchors.centerIn: parent
                width: parent.width - 40
                visible: backend.totals.empty
                text: "Scan or tap an item to start"
                color: Theme.muted
                horizontalAlignment: Text.AlignHCenter
                wrapMode: Text.Wrap
            }
            ListView {
                id: list
                anchors.fill: parent
                clip: true
                model: backend.cartLines
                boundsBehavior: Flickable.StopAtBounds
                ScrollBar.vertical: ScrollBar { policy: ScrollBar.AsNeeded }
                add: Transition { NumberAnimation { property: "opacity"; from: 0; to: 1; duration: Theme.quick } }

                delegate: Item {
                    id: line
                    required property int index
                    required property string name
                    required property string detail
                    required property string qty
                    required property string amount
                    required property string status
                    width: ListView.view.width
                    height: panel.height > 700 ? 100 : 92

                    Label {
                        id: lineName
                        y: 8
                        anchors.left: parent.left
                        anchors.right: lineAmount.left
                        anchors.rightMargin: 12
                        text: line.name
                        font.weight: Font.Medium
                    }
                    Label { id: lineAmount; y: 8; anchors.right: parent.right; text: line.amount; font.weight: Font.DemiBold }
                    Label {
                        anchors.right: parent.right
                        anchors.verticalCenter: stepper.verticalCenter
                        text: line.detail; color: Theme.muted; font.pixelSize: Theme.small
                    }
                    Label {
                        anchors.left: stepper.right
                        anchors.leftMargin: 12
                        anchors.verticalCenter: stepper.verticalCenter
                        text: line.status
                        color: line.status === "Sent" ? Theme.muted : Theme.warn
                        font.pixelSize: Theme.small; font.weight: Font.Medium
                    }
                    Row {
                        id: stepper
                        y: 40
                        PosButton {
                            width: Theme.control; text: "−"; font.pixelSize: 20; leftPadding: 0; rightPadding: 0
                            Accessible.name: "One less " + line.name
                            onClicked: backend.stepQty(line.index, -1)
                        }
                        TextField {
                            id: qtyField
                            width: 58; height: Theme.control
                            text: line.qty
                            horizontalAlignment: TextInput.AlignHCenter
                            font.pixelSize: 17; font.weight: Font.DemiBold; font.features: Theme.digits
                            color: Theme.ink
                            selectionColor: Theme.accent
                            selectedTextColor: Theme.accentInk
                            selectByMouse: true
                            inputMethodHints: Qt.ImhFormattedNumbersOnly
                            Accessible.name: "Quantity of " + line.name
                            background: Rectangle {
                                color: "transparent"; radius: 12
                                border.width: qtyField.activeFocus ? 2 : 0; border.color: Theme.accent
                            }
                            onActiveFocusChanged: if (activeFocus) selectAll()
                            // A scan typed itself in here: discard it, or it would become the quantity.
                            Connections {
                                target: backend
                                enabled: qtyField.activeFocus
                                function onScanned() { qtyField.text = Qt.binding(() => line.qty); qtyField.focus = false }
                            }
                            onEditingFinished: {
                                if (text !== line.qty) backend.setQty(line.index, text)
                                text = Qt.binding(() => line.qty)
                                focus = false
                            }
                        }
                        PosButton {
                            width: Theme.control; text: "+"; font.pixelSize: 20; leftPadding: 0; rightPadding: 0
                            Accessible.name: "One more " + line.name
                            onClicked: backend.stepQty(line.index, 1)
                        }
                    }
                }
                Connections {
                    target: backend
                    function onItemAdded(row) { list.positionViewAtIndex(row, ListView.Contain) }
                }
            }
        }

        ColumnLayout {
            Layout.fillWidth: true
            Layout.topMargin: 12
            spacing: 6
            component Row2: RowLayout {
                property string label
                property string value
                Layout.fillWidth: true
                Label { text: parent.label; color: Theme.muted; Layout.fillWidth: true }
                Label { text: parent.value }
            }
            Row2 { visible: panel.height > 700 && backend.totals.taxes.length > 0; label: "Net"; value: backend.totals.net }
            Repeater {
                model: backend.totals.taxes
                Row2 { required property var modelData; label: modelData.label; value: modelData.amount }
            }
            RowLayout {
                Layout.fillWidth: true
                Layout.topMargin: 4
                Label { text: "Total"; font.pixelSize: Theme.title; font.weight: Font.DemiBold; Layout.alignment: Qt.AlignBaseline }
                Label {
                    text: backend.totals.payable
                    Layout.fillWidth: true
                    Layout.alignment: Qt.AlignBaseline
                    horizontalAlignment: Text.AlignRight
                    font.pixelSize: Theme.hero; font.weight: Font.Bold; font.letterSpacing: -1
                    fontSizeMode: Text.HorizontalFit; minimumPixelSize: 22
                }
            }
        }
        RowLayout {
            Layout.fillWidth: true
            Layout.topMargin: 16
            spacing: 10
            PosButton {
                visible: panel.hospitality
                implicitHeight: 64
                enabled: !backend.totals.empty || backend.floor.current.unsent
                text: "Send order"
                font.pixelSize: 17; font.weight: Font.DemiBold
                onClicked: backend.floor.send()
            }
            PosButton {
                Layout.fillWidth: true
                implicitHeight: 64
                primary: true
                enabled: !backend.totals.empty
                text: backend.totals.empty ? "Pay" : "Pay " + backend.totals.payable
                font.pixelSize: panel.hospitality ? 17 : Theme.title
                font.weight: Font.DemiBold
                onClicked: panel.pay()
            }
        }
    }
    ConfirmDialog { id: confirm }
    Connections {
        target: backend.floor
        function onClosed() { confirm.close() }
        function onConfirmVoid(row, qty, question) { confirm.ask(question, "Void", () => backend.floor.voidLine(row, qty)) }
    }
}
