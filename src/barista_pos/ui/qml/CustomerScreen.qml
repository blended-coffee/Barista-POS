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
    // With a promo, the total goes above the items and the pictures get the rest of the screen.
    readonly property var promos: backend.promos
    readonly property bool promo: backend.setup.promo && promos.length > 0
    readonly property bool beside: wide && !promo  // the total is to the right of the items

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

        Item {
            id: sale
            width: customer.promo && customer.wide ? parent.width * 0.42 : parent.width
            height: customer.promo && !customer.wide ? parent.height * 0.58 : parent.height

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

            Item {
                anchors.fill: parent
                visible: customer.selling

                ColumnLayout {
                    readonly property real gap: (customer.promo ? 24 : 36) * customer.u
                    x: 36 * customer.u
                    y: gap + (customer.promo ? totals.height : 0)
                    width: parent.width - 2 * x - (customer.beside ? totals.width : 0)
                    height: parent.height - 2 * gap - (customer.beside ? 0 : totals.height)
                    spacing: 20 * customer.u
                    Label { visible: !customer.promo; Layout.fillWidth: true; text: backend.setup.shopName || "Your order"; font.pixelSize: 30 * customer.u; font.weight: Font.DemiBold }
                    ListView {
                        id: list
                        objectName: "customerLines"
                        readonly property real size: (customer.promo && customer.wide ? 21 : 26) * customer.u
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
                            Label { Layout.minimumWidth: 1.75 * list.size; text: qty; color: Theme.muted; font.pixelSize: list.size }
                            Label { Layout.fillWidth: true; text: name; font.pixelSize: list.size; font.weight: Font.Medium }
                            Label { text: amount; font.pixelSize: list.size }
                        }
                    }
                }

                Rectangle {
                    id: totals
                    objectName: "customerTotals"
                    width: customer.beside ? parent.width * 0.4 : parent.width
                    height: customer.beside ? parent.height : sums.implicitHeight + 72 * customer.u
                    x: parent.width - width
                    y: customer.promo ? 0 : parent.height - height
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
        }

        Rectangle {
            id: board
            objectName: "customerPromo"
            property int at: 0
            visible: customer.promo
            x: customer.wide ? sale.width : 0
            y: customer.wide ? 0 : sale.height
            width: parent.width - x; height: parent.height - y
            color: Theme.page
            clip: true
            Repeater {
                model: customer.promos
                Image {
                    required property var modelData
                    required property int index
                    anchors.fill: parent
                    source: modelData.url
                    asynchronous: true; autoTransform: true
                    fillMode: Image.PreserveAspectFit  // whole; Setup says which size fills the space
                    sourceSize: Qt.size(1920, 1920)
                    opacity: index === board.at % customer.promos.length ? 1 : 0
                    visible: opacity > 0
                    Behavior on opacity { NumberAnimation { duration: 600 } }
                }
            }
            Timer {
                interval: 8000; repeat: true
                running: customer.visible && customer.promo && customer.promos.length > 1
                onTriggered: board.at = (board.at + 1) % customer.promos.length
            }
        }
        Curtain { id: curtain; target: view }
    }
}
