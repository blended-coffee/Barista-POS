import QtQuick
import QtQuick.Layouts
import QtQuick.Window
import "."

// What the customer sees on a second screen. It shows only this sale, and never takes the keyboard.
Window {
    id: customer
    property string choice: backend.setup.customerScreen  // "", "window" or the name of a screen
    property point registerAt  // where the register's own screen starts
    property bool closing: false
    readonly property bool windowed: choice === "window"
    // The one named, but never the screen the register is on.
    readonly property var place: Qt.application.screens.find(s => s.name === choice && (s.virtualX !== registerAt.x || s.virtualY !== registerAt.y)) || null
    readonly property bool wanted: !closing && backend.setup.registered && choice !== "" && (windowed || place !== null)
    readonly property alias curtain: curtain

    readonly property var pay: backend.pay.state
    readonly property bool paid: pay.done === true
    readonly property bool paying: pay.active === true && !paid
    readonly property bool selling: !paid && !backend.totals.empty
    readonly property real u: Math.max(0.6, Math.min(2.5, Math.min(width / 1280, height / 720)))
    readonly property bool wide: width > height

    title: "Customer screen"
    color: Theme.page
    transientParent: null
    flags: windowed ? Qt.Window | Qt.WindowDoesNotAcceptFocus : Qt.Window | Qt.FramelessWindowHint | Qt.WindowDoesNotAcceptFocus
    width: 960; height: 600
    visibility: Window.Hidden
    // Later, so that all three are up to date.
    onWantedChanged: Qt.callLater(arrange)
    onPlaceChanged: Qt.callLater(arrange)
    onChoiceChanged: Qt.callLater(arrange)
    Component.onCompleted: arrange()
    onClosing: close => { if (!closing && windowed) backend.setOption("customer_screen", "") }

    function arrange() {
        // Only `visibility` is set here: mixing it with `visible` leaves the window in the wrong state.
        if (!wanted) { visibility = Window.Hidden; return }
        if (windowed) {
            width = 960; height = 600
            visibility = Window.Windowed
            return
        }
        screen = place
        x = place.virtualX; y = place.virtualY
        width = place.width; height = place.height
        // On macOS full screen would open a separate space; without a frame it covers the screen anyway.
        visibility = Qt.platform.os === "osx" ? Window.Windowed : Window.FullScreen
    }

    Rectangle {
        id: view
        objectName: "customerView"
        anchors.fill: parent
        color: Theme.page

        ColumnLayout {
            anchors.centerIn: parent
            width: parent.width - 80 * customer.u
            visible: !customer.selling
            spacing: 14 * customer.u
            Label {
                Layout.fillWidth: true; horizontalAlignment: Text.AlignHCenter; wrapMode: Text.Wrap; maximumLineCount: 3
                text: customer.paid ? "Thank you!" : backend.setup.shopName || "Welcome"
                font.pixelSize: 72 * customer.u; font.weight: Font.Bold; font.letterSpacing: -2 * customer.u
            }
            Label {
                Layout.fillWidth: true; horizontalAlignment: Text.AlignHCenter
                visible: customer.paid || !!backend.setup.shopName
                color: Theme.muted; font.pixelSize: 28 * customer.u
                text: !customer.paid ? "Welcome" : customer.pay.hasChange ? "Your change" : "Paid " + customer.pay.total
            }
            Label {
                Layout.fillWidth: true; horizontalAlignment: Text.AlignHCenter
                visible: customer.paid && customer.pay.hasChange === true
                text: customer.pay.change || ""
                font.pixelSize: 110 * customer.u; font.weight: Font.Bold; font.letterSpacing: -3 * customer.u
                fontSizeMode: Text.HorizontalFit; minimumPixelSize: 30
            }
        }

        GridLayout {
            anchors.fill: parent
            visible: customer.selling
            columns: customer.wide ? 2 : 1
            columnSpacing: 0; rowSpacing: 0

            ColumnLayout {
                Layout.fillWidth: true; Layout.fillHeight: true
                Layout.margins: 36 * customer.u
                spacing: 20 * customer.u
                Label { Layout.fillWidth: true; text: backend.setup.shopName || "Your order"; font.pixelSize: 30 * customer.u; font.weight: Font.DemiBold }
                ListView {
                    id: list
                    objectName: "customerLines"
                    Layout.fillWidth: true; Layout.fillHeight: true
                    clip: true
                    interactive: false
                    model: backend.cartLines
                    // Keep what was just added in sight.
                    onCountChanged: Qt.callLater(positionViewAtEnd)
                    Connections { target: backend; function onItemAdded(row) { Qt.callLater(() => list.positionViewAtIndex(row, ListView.Contain)) } }
                    delegate: RowLayout {
                        required property string name
                        required property string qty
                        required property string amount
                        width: ListView.view.width
                        height: 58 * customer.u
                        spacing: 18 * customer.u
                        Label { Layout.minimumWidth: 46 * customer.u; text: qty; color: Theme.muted; font.pixelSize: 26 * customer.u }
                        Label { Layout.fillWidth: true; text: name; font.pixelSize: 26 * customer.u; font.weight: Font.Medium }
                        Label { text: amount; font.pixelSize: 26 * customer.u }
                    }
                }
            }

            Rectangle {
                Layout.fillWidth: !customer.wide
                Layout.fillHeight: customer.wide
                Layout.preferredWidth: customer.wide ? customer.width * 0.4 : -1
                implicitHeight: sums.implicitHeight + 72 * customer.u
                color: Theme.surface
                ColumnLayout {
                    id: sums
                    anchors { left: parent.left; right: parent.right; bottom: parent.bottom; margins: 36 * customer.u }
                    spacing: 10 * customer.u
                    component Pair: RowLayout {
                        property string label
                        property string value
                        Layout.fillWidth: true
                        Label { text: parent.label; color: Theme.muted; Layout.fillWidth: true; font.pixelSize: 22 * customer.u }
                        Label { text: parent.value; font.pixelSize: 22 * customer.u }
                    }
                    Repeater { model: backend.totals.taxes; Pair { required property var modelData; label: modelData.label; value: modelData.amount } }
                    Pair { visible: due.partly; label: "Total"; value: backend.totals.payable }
                    Repeater { model: customer.paying ? customer.pay.payments.filter(p => p.status === "taken") : []; Pair { required property var modelData; label: modelData.mode; value: modelData.amount } }
                    Label { Layout.topMargin: 10 * customer.u; text: due.partly ? "Left to pay" : "Total"; font.pixelSize: 28 * customer.u; font.weight: Font.DemiBold }
                    Label {
                        id: due
                        objectName: "customerTotal"
                        readonly property bool partly: customer.paying && (customer.pay.payments || []).length > 0
                        Layout.fillWidth: true
                        text: partly ? customer.pay.due : backend.totals.payable
                        font.pixelSize: 84 * customer.u; font.weight: Font.Bold; font.letterSpacing: -2 * customer.u
                        fontSizeMode: Text.HorizontalFit; minimumPixelSize: 24
                    }
                }
            }
        }
        Curtain { id: curtain; target: view }
    }
}
