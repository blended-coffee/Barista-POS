import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "."

// Payment for the current sale, then its change and receipt.
Dialog {
    id: dialog
    readonly property var pay: backend.pay
    readonly property var s: pay.state
    property string mode: ""
    readonly property var chosen: pay.modes.find(m => m.mode === mode) || ({ mode: "", type: "", cash: false, bank: false })
    readonly property bool onTerminal: s.terminal === true && chosen.bank && !byHand
    readonly property var loyalty: s.loyalty || ({})
    readonly property bool points: chosen.type === "Points"
    property bool byHand: false  // the terminal is set up, but its code is being typed
    property bool fresh: true  // the next key replaces the suggested amount
    property int confirming: 0
    width: s.done ? 460 : 860
    closePolicy: Popup.NoAutoClose

    function pick(name) { mode = name; byHand = false; problem.text = ""; reference.clear(); suggest() }
    function suggest() { amount.text = points ? String(loyalty.canUse) : s.dueText || ""; fresh = true }
    function key(k) {
        if (k === "⌫") amount.text = fresh ? "" : amount.text.slice(0, -1)
        else amount.text = (fresh ? "" : amount.text) + k
        fresh = false
    }
    function submit() {
        // Enter on the amount moves on to the code, so a card needs no mouse.
        if (!chosen.cash && !points && !onTerminal && reference.text.trim() === "" && !reference.activeFocus) { reference.forceActiveFocus(); return }
        const extra = Number(amount.text.replace(/,/g, "")) - Number(s.dueText)
        if (chosen.type === "Gift" && extra > 0)
            confirm.ask("This certificate is worth " + extra.toFixed(2) + " more than what is left to pay. The rest is lost and isn't given as change.", "Use it", take)
        else take()
    }
    function take() {
        problem.text = points ? pay.redeem(amount.text) : onTerminal ? pay.charge(mode, amount.text) : pay.take(mode, amount.text, reference.text)
        if (problem.text === "") { reference.clear(); amount.forceActiveFocus(); amount.selectAll() }
    }
    function pickFirst() {
        const first = pay.modes.find(m => m.cash) || pay.modes[0]
        pick(first ? first.mode : "")
    }
    function addCard() {
        cardProblem.text = backend.loyalty.accept(cardNumber.text)
        if (cardProblem.text === "") amount.forceActiveFocus()
    }
    function begin() {
        confirming = 0
        cardNumber.clear(); cardProblem.text = ""
        pickFirst()
        open()
        amount.forceActiveFocus()
    }
    Connections {
        target: dialog.pay
        function onOpened() { dialog.begin() }
        function onClosed() { dialog.close() }
        function onChanged() {
            if (dialog.loyalty.has) { cardNumber.clear(); cardProblem.text = "" }
            // Points are no longer offered once they are used up or the card is removed.
            if (dialog.s.active && !dialog.s.done && !dialog.pay.modes.some(m => m.mode === dialog.mode)) dialog.pickFirst()
            else if (dialog.s.active && !dialog.s.done) dialog.suggest()
            else if (dialog.s.done) next.forceActiveFocus()
        }
    }
    Connections {
        target: backend.loyalty
        // The scanner typed the card's number into whichever field had the focus.
        function onScanned() { reference.clear(); cardNumber.clear(); cardProblem.text = "" }
        function onUnknown(number) { confirm.ask("Loyalty card " + number + " isn't registered yet. Register it now?", "Register", () => cardProblem.text = backend.loyalty.register(number)) }
    }

    contentItem: Item {
        implicitHeight: dialog.s.done ? finished.implicitHeight : taking.implicitHeight

        RowLayout {
            id: taking
            anchors.fill: parent
            visible: dialog.s.active === true && !dialog.s.done
            spacing: 28

            ColumnLayout {
                Layout.preferredWidth: 1; Layout.fillWidth: true; Layout.fillHeight: true
                Layout.alignment: Qt.AlignTop
                spacing: 10
                Label { text: dialog.s.title || ""; color: Theme.muted; Layout.fillWidth: true }
                Label { text: dialog.s.due || ""; font.pixelSize: Theme.hero; font.weight: Font.Bold; font.letterSpacing: -1; Layout.fillWidth: true }
                Label {
                    Layout.fillWidth: true
                    color: dialog.s.over ? Theme.bad : Theme.muted; wrapMode: Text.Wrap
                    text: dialog.s.over ? "More was paid than the total. Remove a payment." : "Left to pay of " + (dialog.s.total || "")
                }
                Rectangle {
                    visible: dialog.loyalty.shown === true && dialog.loyalty.has
                    Layout.fillWidth: true
                    implicitHeight: cardBox.implicitHeight + 16
                    radius: 12; color: Theme.raised
                    RowLayout {
                        id: cardBox
                        anchors { left: parent.left; right: parent.right; verticalCenter: parent.verticalCenter; leftMargin: 14; rightMargin: 6 }
                        ColumnLayout {
                            spacing: 2
                            Label { text: dialog.loyalty.title || ""; font.weight: Font.Medium; Layout.fillWidth: true }
                            Label { text: dialog.loyalty.asking ? "Checking points" : dialog.loyalty.points || ""; color: Theme.muted; font.pixelSize: Theme.small; Layout.fillWidth: true }
                            Label { visible: !!dialog.loyalty.note; text: dialog.loyalty.note || ""; color: Theme.warn; font.pixelSize: Theme.small; wrapMode: Text.Wrap; Layout.fillWidth: true }
                        }
                        PosButton { plain: true; text: "Remove card"; enabled: !dialog.s.charging; onClicked: cardProblem.text = backend.loyalty.remove() }
                    }
                }
                RowLayout {
                    visible: dialog.loyalty.shown === true && !dialog.loyalty.has
                    Layout.fillWidth: true
                    spacing: 8
                    enabled: !dialog.s.charging && !dialog.loyalty.asking
                    Field { id: cardNumber; objectName: "cardNumber"; Layout.fillWidth: true; placeholderText: "Loyalty card"; maximumLength: 140; onAccepted: dialog.addCard() }
                    PosButton { text: dialog.loyalty.asking ? "Checking" : "Add card"; onClicked: dialog.addCard() }
                }
                Label { id: cardProblem; visible: text !== ""; color: Theme.bad; Layout.fillWidth: true; wrapMode: Text.Wrap }
                Repeater {
                    model: dialog.s.payments || []
                    Rectangle {
                        id: paid
                        required property var modelData
                        readonly property bool unknown: modelData.status === "unknown"
                        Layout.fillWidth: true
                        implicitHeight: box.implicitHeight + 16
                        radius: 12; color: Theme.raised
                        ColumnLayout {
                            id: box
                            anchors { left: parent.left; right: parent.right; verticalCenter: parent.verticalCenter; leftMargin: 14; rightMargin: 6 }
                            spacing: 6
                            RowLayout {
                                Label { text: paid.modelData.mode; font.weight: Font.Medium }
                                Label { text: paid.modelData.status === "charging" ? "Waiting for the terminal" : paid.modelData.reference; color: Theme.muted; Layout.fillWidth: true }
                                Label { text: paid.modelData.amount; font.weight: Font.Medium; Layout.minimumHeight: Theme.control; verticalAlignment: Text.AlignVCenter; rightPadding: remove.visible ? 0 : 10 }
                                PosButton {
                                    id: remove
                                    visible: paid.modelData.status === "taken"
                                    plain: true; text: "Remove"; enabled: !dialog.s.charging
                                    onClicked: {
                                        if (!paid.modelData.refund) { dialog.pay.remove(paid.modelData.id); return }
                                        const id = paid.modelData.id
                                        confirm.ask("Refund " + paid.modelData.mode + " " + paid.modelData.amount + " to the customer first. Remove it here?", "Remove", () => dialog.pay.remove(id))
                                    }
                                }
                            }
                            Label {
                                visible: paid.unknown
                                Layout.fillWidth: true; wrapMode: Text.Wrap; color: Theme.bad
                                text: "The terminal didn't confirm this. Look at the terminal: was it approved?"
                            }
                            RowLayout {
                                visible: paid.unknown
                                Layout.bottomMargin: 6
                                spacing: 8
                                Field {
                                    id: code
                                    visible: dialog.confirming === paid.modelData.id
                                    Layout.fillWidth: true; placeholderText: "Approval code"
                                    background: Rectangle { radius: 12; color: Theme.surface; border.width: code.activeFocus ? 2 : 0; border.color: Theme.accent }
                                    onAccepted: approved.clicked()
                                }
                                PosButton {
                                    id: approved
                                    text: code.visible ? "Save" : "Approved"
                                    primary: true
                                    onClicked: {
                                        if (!code.visible) { dialog.confirming = paid.modelData.id; code.forceActiveFocus() }
                                        else problem.text = dialog.pay.confirm(paid.modelData.id, code.text)
                                    }
                                }
                                PosButton {
                                    text: "Not charged"
                                    onClicked: { const id = paid.modelData.id; confirm.ask("Only continue if the terminal shows no approved payment. Otherwise the customer could be charged twice.", "Not charged", () => dialog.pay.remove(id)) }
                                }
                            }
                        }
                    }
                }
                Item { Layout.fillHeight: true }
                PosButton {
                    text: "Back"; plain: true
                    enabled: !dialog.s.charging
                    onClicked: dialog.pay.leave()
                }
            }

            ColumnLayout {
                Layout.preferredWidth: 1; Layout.fillWidth: true
                Layout.alignment: Qt.AlignTop
                spacing: 10
                enabled: !dialog.s.charging
                Flow {
                    Layout.fillWidth: true
                    spacing: 8
                    Repeater {
                        model: dialog.pay.modes
                        Chip {
                            required property var modelData
                            text: modelData.mode; rest: Theme.raised
                            current: dialog.mode === modelData.mode
                            onClicked: dialog.pick(modelData.mode)
                        }
                    }
                }
                Label {
                    color: Theme.muted; font.pixelSize: Theme.small
                    text: ({ Cash: "Cash received", Bank: "Amount on this card", Gift: "Value of the certificate", Points: "Points to use" })[dialog.chosen.type] || "Amount paid this way"
                }
                Field {
                    id: amount
                    Layout.fillWidth: true
                    implicitHeight: 64
                    font.pixelSize: 26; font.weight: Font.DemiBold
                    horizontalAlignment: Text.AlignRight
                    Accessible.name: "Amount"
                    onActiveFocusChanged: if (activeFocus) selectAll()
                    onTextEdited: dialog.fresh = false
                    onAccepted: dialog.submit()
                }
                Label {
                    visible: !dialog.chosen.cash
                    Layout.fillWidth: true; wrapMode: Text.Wrap; color: Theme.muted; font.pixelSize: Theme.small
                    text: dialog.points ? dialog.loyalty.rate : ({ Bank: "More than one card? Enter what this card pays, then add the next.", Gift: "More than one certificate? Add them one at a time." })[dialog.chosen.type] || "You can pay the rest another way."
                }
                Flow {
                    visible: dialog.chosen.cash
                    Layout.fillWidth: true
                    spacing: 8
                    Repeater {
                        model: dialog.s.quick || []
                        Chip {
                            required property var modelData
                            text: modelData.label; rest: Theme.raised
                            onClicked: { amount.text = modelData.text; dialog.fresh = true }
                        }
                    }
                }
                Field {
                    id: reference
                    visible: !dialog.chosen.cash && !dialog.points && !dialog.onTerminal
                    Layout.fillWidth: true
                    placeholderText: ({ Bank: "Approval code", Gift: "Certificate number" })[dialog.chosen.type] || "Reference number"
                    onAccepted: dialog.submit()
                }
                GridLayout {
                    Layout.fillWidth: true
                    columns: 3; columnSpacing: 8; rowSpacing: 8
                    Repeater {
                        model: ["1", "2", "3", "4", "5", "6", "7", "8", "9", ".", "0", "⌫"]
                        PosButton {
                            required property string modelData
                            Layout.fillWidth: true; Layout.preferredWidth: 1
                            implicitHeight: dialog.parent && dialog.parent.height < 780 ? 42 : 54
                            text: modelData; font.pixelSize: 20
                            Accessible.name: modelData === "⌫" ? "Delete last digit" : modelData
                            onClicked: dialog.key(modelData)
                        }
                    }
                }
                Label { id: problem; visible: text !== ""; color: Theme.bad; Layout.fillWidth: true; wrapMode: Text.Wrap }
                PosButton {
                    Layout.fillWidth: true
                    implicitHeight: 64
                    primary: true
                    font.pixelSize: 18; font.weight: Font.DemiBold
                    enabled: dialog.s.settled ? (dialog.s.payments || []).length === 0 : dialog.mode !== "" && !dialog.s.over
                    text: dialog.s.settled ? "Finish sale" : dialog.onTerminal ? "Charge card" : dialog.points ? "Use points" : "Take " + dialog.mode.toLowerCase()
                    onClicked: dialog.s.settled ? dialog.pay.finish() : dialog.submit()
                }
                PosButton {
                    visible: dialog.s.terminal === true && dialog.chosen.bank
                    Layout.fillWidth: true
                    plain: true
                    text: dialog.byHand ? "Use the terminal" : "Enter an approval code instead"
                    onClicked: dialog.byHand = !dialog.byHand
                }
            }
        }

        ColumnLayout {
            id: finished
            anchors.fill: parent
            visible: dialog.s.done === true
            spacing: 6
            Label { text: "Paid"; color: Theme.good; font.pixelSize: Theme.title; font.weight: Font.DemiBold }
            Label { text: dialog.s.hasChange ? "Change" : "Total"; color: Theme.muted; Layout.topMargin: 10 }
            Label {
                text: (dialog.s.hasChange ? dialog.s.change : dialog.s.total) || ""
                font.pixelSize: 52; font.weight: Font.Bold; font.letterSpacing: -1.5
                Layout.fillWidth: true; fontSizeMode: Text.HorizontalFit; minimumPixelSize: 24
            }
            Label { text: (dialog.s.receipt || "") + (dialog.s.hasChange ? ", total " + dialog.s.total : ""); color: Theme.muted; Layout.fillWidth: true }
            Label { visible: !!dialog.s.unused; text: (dialog.s.unused || "") + " of the gift certificate wasn't used"; color: Theme.warn; Layout.fillWidth: true }
            Label { visible: !!dialog.s.loyaltyNote; text: dialog.s.loyaltyNote || ""; color: Theme.muted; wrapMode: Text.Wrap; Layout.fillWidth: true }
            PosButton {
                id: next
                Layout.fillWidth: true; Layout.topMargin: 18
                implicitHeight: 64; primary: true
                font.pixelSize: 18; font.weight: Font.DemiBold
                text: "Next sale"
                onClicked: dialog.pay.leave()
                Keys.onReturnPressed: clicked()
                Keys.onEnterPressed: clicked()
            }
            PosButton { visible: dialog.s.canPrint === true; Layout.fillWidth: true; plain: true; text: "Print receipt"; onClicked: dialog.pay.printReceipt() }
        }
    }
    ConfirmDialog { id: confirm }
}
