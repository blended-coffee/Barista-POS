import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "."

ApplicationWindow {
    id: window
    width: 1366; height: 820
    minimumWidth: 1280; minimumHeight: 720
    visible: true
    title: "Barista POS"
    color: Theme.page

    readonly property bool hospitality: backend.setup.industry === "hospitality"
    // "home" is the sale, or in hospitality the tables until an order is opened.
    property string screen: "home"
    readonly property bool registered: backend.setup.registered
    readonly property bool onSale: registered && screen === "home" && (!hospitality || backend.floor.current.active)
    readonly property bool selling: onSale && Overlay.overlay.visibleChildren.length === 0
    onSellingChanged: backend.setScanning(selling)

    Binding { target: Theme; property: "dark"; value: backend.dark }
    Shortcut { sequence: "F2"; enabled: window.selling; onActivated: sale.focusSearch() }
    Shortcut { sequence: "F12"; enabled: window.selling && !backend.totals.empty; onActivated: window.pay() }

    function pay() { toast.show("info", "The payment screen is the next part to be built.") }

    RegisterScreen { objectName: "registerScreen"; anchors.fill: parent; visible: !window.registered }

    ColumnLayout {
        anchors.fill: parent
        spacing: 0
        visible: window.registered

        Rectangle {
            Layout.fillWidth: true
            implicitHeight: 72
            color: Theme.page
            RowLayout {
                anchors.fill: parent
                anchors.leftMargin: 20
                anchors.rightMargin: 12
                spacing: 4
                Label { text: "Barista POS"; font.pixelSize: Theme.title; font.weight: Font.Bold; font.letterSpacing: -0.4 }
                PosButton { text: backend.setup.registerName; plain: true; Accessible.name: "Switch register, now " + text; onClicked: backend.leaveRegister() }
                PosButton { text: backend.setup.cashier || "Set cashier"; plain: true; onClicked: cashierDialog.open() }
                Label {
                    Layout.fillWidth: true
                    text: backend.busy; color: Theme.muted; horizontalAlignment: Text.AlignRight; rightPadding: 12
                }
                PosButton {
                    visible: window.hospitality; text: "Tables"; plain: true
                    onClicked: { backend.floor.leave(); window.screen = "home" }
                }
                PosButton { visible: !window.hospitality && window.screen !== "home"; text: "Sale"; plain: true; onClicked: window.screen = "home" }
                PosButton { text: "Orders"; plain: true; onClicked: toast.show("info", "The Orders screen isn't built yet.") }
                PosButton { text: "Get items"; plain: true; enabled: backend.busy === ""; onClicked: backend.getItems() }
                PosButton { text: Theme.dark ? "Light" : "Dark"; plain: true; onClicked: backend.toggleDark() }
                PosButton { text: "Data"; plain: true; onClicked: window.screen = "data" }
                PosButton { text: "Setup"; plain: true; onClicked: window.screen = "setup" }
            }
        }
        SaleScreen {
            id: sale
            visible: window.onSale
            Layout.fillWidth: true; Layout.fillHeight: true
            onOpenSetup: window.screen = "setup"
            onOpenData: window.screen = "data"
            onPay: window.pay()
        }
        TablesScreen {
            visible: window.screen === "home" && !window.onSale
            Layout.fillWidth: true; Layout.fillHeight: true
            onOpenData: { window.screen = "data"; dataScreen.show("areas") }
        }
        DataScreen {
            id: dataScreen
            objectName: "dataScreen"
            visible: window.screen === "data"
            Layout.fillWidth: true; Layout.fillHeight: true
        }
        SetupScreen {
            objectName: "setupScreen"
            visible: window.screen === "setup"
            Layout.fillWidth: true; Layout.fillHeight: true
            onDone: window.screen = "home"
            onOpenData: kind => { window.screen = "data"; dataScreen.show(kind) }
        }
    }

    Rectangle {
        id: toast
        property string kind: "info"
        function show(k, text) { kind = k; toastText.text = text; opacity = 1; hide.interval = k === "bad" ? 7000 : 3500; hide.restart() }
        x: 20
        anchors.bottom: parent.bottom
        anchors.bottomMargin: 20
        width: Math.min(toastText.implicitWidth + 52, 640)
        height: toastText.height + 32
        radius: Theme.radius
        color: Theme.ink
        opacity: 0
        visible: opacity > 0
        Behavior on opacity { NumberAnimation { duration: Theme.quick } }
        Rectangle {
            width: 8; height: 8; radius: 4; x: 18; y: 21
            // The toast is inverted, so it uses fixed status colours that read on both.
            color: toast.kind === "bad" ? "#e5483d" : toast.kind === "good" ? "#2fae72" : Theme.muted
        }
        Label {
            id: toastText
            x: 36; y: 16
            width: Math.min(implicitWidth, 588)
            color: Theme.page; wrapMode: Text.Wrap; elide: Text.ElideNone
        }
        Timer { id: hide; onTriggered: toast.opacity = 0 }
        TapHandler { onTapped: toast.opacity = 0 }
        Connections { target: backend; function onMessage(kind, text) { toast.show(kind, text) } }
    }

    ChoiceDialog {
        id: cashierDialog
        objectName: "cashierDialog"
        heading: "Who is selling?"
        options: backend.cashiers.map(name => ({ id: name, name: name, note: "" }))
        current: backend.setup.cashier
        closePolicy: backend.setup.signedIn ? Popup.CloseOnEscape | Popup.CloseOnPressOutside : Popup.NoAutoClose
        addLabel: "New cashier's name"
        add: name => backend.addCashier(name)
        onChosen: name => backend.setCashier(name)
    }
    // After choosing a register, and again if the current cashier is deactivated on the Data screen.
    readonly property bool needsCashier: registered && !backend.setup.signedIn
    onNeedsCashierChanged: needsCashier ? cashierDialog.open() : cashierDialog.close()
    onRegisteredChanged: if (registered) screen = "home"
    Component.onCompleted: if (needsCashier) cashierDialog.open()
}
