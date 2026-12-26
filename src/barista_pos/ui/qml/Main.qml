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

    // Changing mode: lay a picture of the old colours over the window and fade it out, so
    // everything changes together.
    readonly property bool dark: backend.dark
    onDarkChanged: customerScreen.curtain.hold(() => curtain.hold(() => { Theme.dark = backend.dark }))
    Component.onCompleted: { Theme.dark = backend.dark; if (needsCashier) cashierDialog.open() }
    Curtain { id: curtain; objectName: "curtain"; target: scene }

    CustomerScreen {
        id: customerScreen
        objectName: "customerScreen"
        registerAt: Qt.point(scene.Screen.virtualX, scene.Screen.virtualY)
        // Some systems give it the keyboard anyway: hand that, and so the scanner, straight back.
        onActiveChanged: if (active) Qt.callLater(window.requestActivate)
    }
    // The app ends when its last window closes, so the customer screen has to go first.
    onClosing: { customerScreen.closing = true; customerScreen.close() }

    Shortcut { sequence: "F2"; enabled: window.selling; onActivated: sale.focusSearch() }
    Shortcut { sequence: "F12"; enabled: window.selling && !backend.totals.empty; onActivated: window.pay() }

    function pay() { backend.pay.start() }

    Rectangle {
        id: scene
        anchors.fill: parent
        color: Theme.page
        RegisterScreen { objectName: "registerScreen"; anchors.fill: parent; visible: !window.registered }
        ThemeToggle { visible: !window.registered; anchors { top: parent.top; right: parent.right; margins: 12 } }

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
                    PosButton { text: "Orders"; plain: true; onClicked: window.screen = "orders" }
                    PosButton { visible: backend.setup.useERPNext; text: "Sync ERPNext"; plain: true; enabled: backend.busy === ""; onClicked: backend.getItems() }
                    PosButton { text: "Data"; plain: true; onClicked: window.screen = "data" }
                    PosButton { text: "Setup"; plain: true; onClicked: window.screen = "setup" }
                    ThemeToggle {}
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
            OrdersScreen {
                objectName: "ordersScreen"
                visible: window.screen === "orders"
                Layout.fillWidth: true; Layout.fillHeight: true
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
                onWhatsNew: whatsNew.showAll()
                onOpenData: kind => { window.screen = "data"; dataScreen.show(kind) }
            }
        }

        Rectangle {
            id: toast
            objectName: "toast"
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
        onChosen: name => { if (backend.needsPin(name)) pinDialog.ask(name); else backend.signIn(name, "") }
    }
    Dialog {
        id: pinDialog
        property string cashier
        function ask(name) { cashier = name; pin.clear(); wrongPin.text = ""; open(); pin.forceActiveFocus() }
        function submit() {
            wrongPin.text = backend.signIn(cashier, pin.text)
            if (wrongPin.text === "") close(); else pin.clear()
        }
        closePolicy: Popup.NoAutoClose
        contentItem: ColumnLayout {
            spacing: 14
            Label { text: "PIN for " + pinDialog.cashier; font.pixelSize: Theme.title; font.weight: Font.DemiBold; Layout.fillWidth: true }
            Field { id: pin; Layout.fillWidth: true; echoMode: TextInput.Password; inputMethodHints: Qt.ImhDigitsOnly; maximumLength: 8; horizontalAlignment: Text.AlignHCenter; font.pixelSize: 24; onAccepted: pinDialog.submit() }
            GridLayout {
                Layout.fillWidth: true
                columns: 3; columnSpacing: 8; rowSpacing: 8
                Repeater {
                    model: ["1", "2", "3", "4", "5", "6", "7", "8", "9", "Back", "0", "OK"]
                    PosButton {
                        required property string modelData
                        Layout.fillWidth: true; Layout.preferredWidth: 1
                        implicitHeight: 54
                        primary: modelData === "OK"
                        text: modelData; font.pixelSize: modelData.length > 1 ? Theme.body : 20
                        onClicked: {
                            if (modelData === "OK") pinDialog.submit()
                            else if (modelData === "Back") { pinDialog.close(); if (window.needsCashier) cashierDialog.open() }
                            else pin.insert(pin.length, modelData)
                        }
                    }
                }
            }
            Label { id: wrongPin; visible: text !== ""; color: Theme.bad }
        }
    }
    WhatsNew { id: whatsNew; objectName: "whatsNew" }
    // After an update, once the cashier is known. A payment that was interrupted goes first; then it waits for the next time.
    function tellNews() { if (registered && !needsCashier && !backend.pay.state.active && !backend.pay.state.done) whatsNew.showUpdate() }
    PayDialog { id: payDialog; objectName: "payDialog" }
    // After choosing a register, and again if the current cashier is deactivated on the Data screen.
    readonly property bool needsCashier: registered && !backend.setup.signedIn
    onNeedsCashierChanged: {
        if (needsCashier) { cashierDialog.open(); return }
        cashierDialog.close()
        if (registered) Qt.callLater(tellNews)
    }
    onRegisteredChanged: if (registered) screen = "home"
}
