import QtQuick
import QtQuick.Controls
import QtQuick.Dialogs
import QtQuick.Layouts
import "."

Flickable {
    id: page
    signal done()
    signal whatsNew()
    signal openData(string kind)
    readonly property bool hospitality: backend.setup.industry === "hospitality"
    contentHeight: cards.height + 40
    onVisibleChanged: if (visible) backend.findPrinters()
    clip: true
    boundsBehavior: Flickable.StopAtBounds
    ScrollBar.vertical: ScrollBar { policy: ScrollBar.AsNeeded }

    component Caption: Label { color: Theme.muted; font.pixelSize: Theme.small; Layout.topMargin: 6 }
    component Card: Rectangle {
        default property alias content: body.data
        property string heading
        Layout.fillWidth: true
        implicitHeight: body.height + 48
        radius: 20
        color: Theme.surface
        ColumnLayout {
            id: body
            x: 28; y: 24
            width: parent.width - 56
            spacing: 8
            Label { text: parent.parent.heading; font.pixelSize: Theme.title; font.weight: Font.DemiBold }
        }
    }

    component Toggle: AbstractButton {
        id: toggle
        checkable: true
        Layout.fillWidth: true
        implicitHeight: Theme.control
        focusPolicy: Qt.TabFocus
        contentItem: RowLayout {
            spacing: 12
            Label { text: toggle.text; Layout.fillWidth: true }
            Rectangle {
                implicitWidth: 46; implicitHeight: 28; radius: 14
                color: toggle.checked ? Theme.accent : Theme.pressed
                border.width: toggle.visualFocus ? 2 : 0; border.color: Theme.ink
                Rectangle { width: 22; height: 22; radius: 11; y: 3; x: toggle.checked ? 21 : 3; color: toggle.checked ? Theme.accentInk : Theme.surface; Behavior on x { NumberAnimation { duration: Theme.quick } } }
            }
        }
    }

    ColumnLayout {
        id: cards
        width: Math.min(page.width - 40, 640)
        x: (page.width - width) / 2
        y: 4
        spacing: 16

        RowLayout {
            Label { text: "Setup"; font.pixelSize: 28; font.weight: Font.Bold; Layout.fillWidth: true }
            PosButton { text: "Done"; plain: true; onClicked: page.done() }
        }

        Card {
            heading: "Register"
            RowLayout {
                Layout.fillWidth: true
                spacing: 10
                ColumnLayout { Layout.fillWidth: true; Caption { text: "Name" } Field { id: registerName; Layout.fillWidth: true; text: backend.setup.registerName } }
                ColumnLayout { Layout.preferredWidth: 160; Layout.fillWidth: false; Caption { text: "Code" } Field { id: registerCode; Layout.fillWidth: true; text: backend.setup.register } }
            }
            Label {
                Layout.fillWidth: true; wrapMode: Text.Wrap; color: Theme.muted; font.pixelSize: Theme.small
                text: "Created " + backend.setup.createdAt + ". Except for Appearance, everything on this page belongs to this register. It is saved on this computer."
            }
            Label { id: registerProblem; visible: text !== ""; color: Theme.bad; Layout.fillWidth: true; wrapMode: Text.Wrap }
            PosButton {
                Layout.topMargin: 6
                text: "Save register"
                enabled: registerName.text !== backend.setup.registerName || registerCode.text !== backend.setup.register
                onClicked: registerProblem.text = backend.setRegister(registerName.text, registerCode.text)
            }
        }

        Card {
            heading: "Appearance"
            Flow {
                Layout.fillWidth: true
                spacing: 8
                Repeater {
                    model: [["system", "Same as computer"], ["light", "Light"], ["dark", "Dark"]]
                    Chip {
                        required property var modelData
                        text: modelData[1]; rest: Theme.raised
                        current: backend.appearance === modelData[0]
                        onClicked: backend.setAppearance(modelData[0])
                    }
                }
            }
            Label { Layout.fillWidth: true; wrapMode: Text.Wrap; color: Theme.muted; font.pixelSize: Theme.small; text: "Used by every register on this computer." }
        }

        Card {
            heading: "Industry"
            IndustryChoice { Layout.fillWidth: true; value: backend.setup.industry; onPicked: key => backend.setIndustry(key) }
            RowLayout {
                visible: page.hospitality
                Layout.topMargin: 6
                spacing: 8
                PosButton { text: "Servers"; onClicked: page.openData("servers") }
                PosButton { text: "Areas"; onClicked: page.openData("areas") }
                PosButton { text: "Tables"; onClicked: page.openData("tables") }
            }
        }

        Card {
            id: second
            heading: "Customer screen"
            readonly property string chosen: backend.setup.customerScreen
            readonly property var others: Qt.application.screens.filter(s => s.virtualX !== Screen.virtualX || s.virtualY !== Screen.virtualY)
            // The part of the customer screen that a promo fills, in pixels. Until a screen is chosen, that of a common one.
            readonly property string promoSize: {
                const s = others.find(s => s.name === chosen)
                const w = s ? s.width * s.devicePixelRatio : 1920, h = s ? s.height * s.devicePixelRatio : 1080
                return w > h ? Math.round(w * 0.58) + " × " + Math.round(h) : Math.round(w) + " × " + Math.round(h * 0.42)
            }
            readonly property bool missing: chosen !== "" && chosen !== "window" && !others.some(s => s.name === chosen)
            Label { Layout.fillWidth: true; wrapMode: Text.Wrap; color: Theme.muted; text: "Shows customers their items, the total and their change." }
            Flow {
                Layout.fillWidth: true
                spacing: 8
                Chip { text: "Off"; rest: Theme.raised; current: second.chosen === ""; onClicked: backend.setOption("customer_screen", "") }
                Repeater {
                    model: second.others
                    Chip {
                        required property var modelData
                        text: modelData.name + ", " + modelData.width + " × " + modelData.height; rest: Theme.raised
                        current: second.chosen === modelData.name
                        onClicked: backend.setOption("customer_screen", modelData.name)
                    }
                }
                Chip { text: "In a window"; rest: Theme.raised; current: second.chosen === "window"; onClicked: backend.setOption("customer_screen", "window") }
            }
            Label {
                visible: second.missing || second.others.length === 0
                Layout.fillWidth: true; wrapMode: Text.Wrap; font.pixelSize: Theme.small
                color: second.missing ? Theme.bad : Theme.muted
                text: second.missing ? second.chosen + " isn't connected, or the register is on it. The customer screen opens when it is available."
                    : "No second screen is connected. Connect one and set the computer to extend its display, not mirror it."
            }
            Toggle { objectName: "promoToggle"; text: "Show an advertisement or promo"; checked: backend.setup.promo; onToggled: backend.setOption("promo", checked) }
            Flow {
                visible: backend.setup.promo && backend.promos.length > 0
                Layout.fillWidth: true
                spacing: 12
                Repeater {
                    model: backend.promos
                    Column {
                        required property var modelData
                        required property int index
                        spacing: 4
                        Rectangle {
                            width: 136; height: 136; radius: 12
                            color: Theme.raised
                            Image { anchors { fill: parent; margins: 6 } source: parent.parent.modelData.url; asynchronous: true; autoTransform: true; fillMode: Image.PreserveAspectFit; sourceSize: Qt.size(272, 272) }
                        }
                        PosButton { width: 136; text: "Remove"; plain: true; Accessible.name: "Remove picture " + (parent.index + 1); onClicked: backend.removePromo(parent.modelData.id) }
                    }
                }
            }
            PosButton { visible: backend.setup.promo; text: "Add pictures"; onClicked: promoFiles.open() }
            Label { objectName: "promoSize"; visible: backend.setup.promo; Layout.fillWidth: true; text: "Best picture size: " + second.promoSize + " pixels"; font.weight: Font.DemiBold }
            Label {
                visible: backend.setup.promo
                Layout.fillWidth: true; wrapMode: Text.Wrap; color: Theme.muted; font.pixelSize: Theme.small
                text: "This size fills the promo space. Other sizes are shown whole, with empty space around them. Use PNG, JPG, WebP or SVG."
                    + (backend.promos.length > 1 ? " Pictures change every 8 seconds." : "")
            }
            FileDialog {
                id: promoFiles
                fileMode: FileDialog.OpenFiles
                nameFilters: ["Pictures (*.png *.jpg *.jpeg *.webp *.svg)"]
                onAccepted: { for (const file of selectedFiles) backend.addPromo(file) }
            }
        }

        Card {
            heading: "Receipt printer and cash drawer"
            PrinterFields {
                id: receiptPrinter
                Layout.fillWidth: true
                kind: backend.setup.receiptKind; target: backend.setup.receiptTarget; paper: backend.setup.receiptWidth
                onChanged: (kind, target, paper) => backend.setReceipt(kind, target, paper)
                onTest: backend.sales.testReceipt()
            }
            Toggle { visible: receiptPrinter.on; text: "Print a receipt after every sale"; checked: backend.setup.receiptAuto; onToggled: backend.setOption("receipt_auto", checked) }
            Toggle { visible: receiptPrinter.on && !receiptPrinter.office; text: "A cash drawer is plugged into this printer"; checked: backend.setup.drawer; onToggled: backend.setOption("drawer", checked) }
            PosButton { visible: receiptPrinter.on && !receiptPrinter.office && backend.setup.drawer; text: "Open drawer"; onClicked: backend.sales.openDrawer() }
            Caption { visible: receiptPrinter.on; text: "Last line of the receipt" }
            Field { visible: receiptPrinter.on; Layout.fillWidth: true; maximumLength: 200; text: backend.setup.receiptFooter; onEditingFinished: backend.setOption("receipt_footer", text) }
        }

        Card {
            heading: "Kitchen printer"
            visible: page.hospitality
            PrinterFields {
                Layout.fillWidth: true
                kind: backend.setup.kitchenKind; target: backend.setup.kitchenTarget; paper: backend.setup.kitchenWidth
                onChanged: (kind, target, paper) => backend.setKitchen(kind, target, paper)
                onTest: backend.floor.testKitchen()
            }
        }

        Card {
            heading: "Kitchen display"
            visible: page.hospitality
            readonly property bool ready: backend.setup.useERPNext && backend.setup.siteUrl !== "" && backend.setup.posProfile !== ""
            id: display
            Label {
                Layout.fillWidth: true; wrapMode: Text.Wrap; color: Theme.muted
                text: display.ready ? "Sends orders to barista_app on your ERPNext site, for Barista KDS and Barista OSD."
                    : "Needs barista_app on your ERPNext site. Turn on ERPNext below, connect to it and choose a POS Profile first."
            }
            Toggle { objectName: "displayToggle"; visible: display.ready; text: "Send orders to the kitchen display"; checked: backend.setup.kitchenDisplay; onToggled: { backend.setOption("kitchen_display", checked); if (checked) backend.kitchen.test() } }
            PosButton { visible: display.ready; text: backend.kitchen.testing ? "Testing" : "Test connection"; enabled: !backend.kitchen.testing; onClicked: backend.kitchen.test() }
            Label {
                visible: backend.kitchen.waiting > 0
                Layout.fillWidth: true; wrapMode: Text.Wrap; color: Theme.warn; font.pixelSize: Theme.small
                text: backend.kitchen.waiting + (backend.kitchen.waiting === 1 ? " order is" : " orders are") + " waiting to be sent."
                    + (backend.setup.kitchenDisplay ? " This is tried every few seconds." : "")
            }
        }

        Card {
            heading: "Barcode scanner"
            Flow {
                Layout.fillWidth: true
                spacing: 8
                Chip { text: "Types like a keyboard"; rest: Theme.raised; current: backend.setup.scannerPort === ""; onClicked: backend.setOption("scanner_port", "") }
                Repeater {
                    model: page.visible ? backend.scannerPorts : []
                    Chip {
                        required property string modelData
                        text: modelData; rest: Theme.raised
                        current: backend.setup.scannerPort === modelData
                        onClicked: backend.setOption("scanner_port", modelData)
                    }
                }
            }
            Label { Layout.fillWidth: true; wrapMode: Text.Wrap; color: Theme.muted; text: "Most USB scanners type like a keyboard and need no setup. Choose a port only for a serial scanner." }
        }

        Card {
            heading: "Payment terminal"
            Flow {
                visible: backend.setup.demo
                Layout.fillWidth: true
                spacing: 8
                Chip { text: "Separate terminal"; rest: Theme.raised; current: backend.setup.terminal === ""; onClicked: backend.setOption("terminal", "") }
                Chip { text: "Pretend terminal (demo)"; rest: Theme.raised; current: backend.setup.terminal === "simulator"; onClicked: backend.setOption("terminal", "simulator") }
            }
            Label {
                Layout.fillWidth: true; wrapMode: Text.Wrap; color: Theme.muted
                text: backend.setup.terminal ? "Approves every card after a moment. Amounts ending in .01 are declined, and .02 never answer."
                    : "Charge the card on your terminal, then type its approval code when you take the payment."
            }
        }

        Card {
            heading: "Shop"
            Label {
                visible: backend.setup.fromERPNext
                Layout.fillWidth: true; wrapMode: Text.Wrap; color: Theme.muted
                text: "The currency comes from your POS Profile, so the symbol here isn't used."
            }
            RowLayout {
                Layout.fillWidth: true
                spacing: 10
                ColumnLayout { Layout.fillWidth: true; Caption { text: "Shop name" } Field { id: shopName; Layout.fillWidth: true; text: backend.setup.shopName } }
                ColumnLayout { Layout.preferredWidth: 130; Layout.fillWidth: false; Caption { text: "Currency symbol" } Field { id: symbol; Layout.fillWidth: true; text: backend.setup.shopSymbol; placeholderText: "₱" } }
            }
            Label { id: shopProblem; visible: text !== ""; color: Theme.bad; Layout.fillWidth: true; wrapMode: Text.Wrap }
            PosButton {
                Layout.topMargin: 6
                text: "Save shop details"
                onClicked: shopProblem.text = backend.setShop(shopName.text, symbol.text)
            }
        }

        Card {
            id: taxes
            heading: "Taxes"
            readonly property bool own: !backend.setup.fromERPNext
            Label {
                Layout.fillWidth: true; wrapMode: Text.Wrap; color: Theme.muted
                text: !taxes.own ? "These come from your POS Profile. Change them in ERPNext, then press Sync ERPNext."
                    : backend.setup.taxes.length ? "Applied to every item sold on this register."
                    : "No taxes. Add one only if your shop charges it."
            }
            Repeater {
                model: backend.setup.taxes
                Rectangle {
                    required property var modelData
                    required property int index
                    Layout.fillWidth: true
                    implicitHeight: 56; radius: 12; color: Theme.raised
                    RowLayout {
                        anchors { fill: parent; leftMargin: 16; rightMargin: 6 }
                        spacing: 12
                        Label { text: modelData.label; font.weight: Font.Medium; elide: Text.ElideRight; Layout.fillWidth: true }
                        Label { text: modelData.inclusive ? "Included in prices" : "Added to prices"; color: Theme.muted }
                        PosButton { visible: taxes.own; plain: true; text: "Remove"; onClicked: taxProblem.text = backend.removeTax(index) }
                    }
                }
            }
            RowLayout {
                visible: taxes.own
                Layout.fillWidth: true
                spacing: 10
                ColumnLayout { Layout.fillWidth: true; Caption { text: "Tax name" } Field { id: taxName; Layout.fillWidth: true; placeholderText: "VAT" } }
                ColumnLayout { Layout.preferredWidth: 130; Layout.fillWidth: false; Caption { text: "Rate %" } Field { id: taxRate; Layout.fillWidth: true; placeholderText: "12" } }
            }
            RowLayout {
                id: taxMode
                property bool inclusive: true
                visible: taxes.own
                spacing: 8
                Chip { text: "Included in prices"; rest: Theme.raised; current: taxMode.inclusive; onClicked: taxMode.inclusive = true }
                Chip { text: "Added to prices"; rest: Theme.raised; current: !taxMode.inclusive; onClicked: taxMode.inclusive = false }
            }
            Label { id: taxProblem; visible: text !== ""; color: Theme.bad; Layout.fillWidth: true; wrapMode: Text.Wrap }
            PosButton {
                visible: taxes.own
                Layout.topMargin: 6
                text: "Add tax"
                onClicked: {
                    taxProblem.text = backend.addTax(taxName.text, taxRate.text, taxMode.inclusive)
                    if (taxProblem.text === "") { taxName.clear(); taxRate.clear() }
                }
            }
        }

        Card {
            id: loyalty
            heading: "Loyalty cards"
            readonly property bool own: backend.setup.loyalty && !backend.setup.useERPNext
            Toggle { objectName: "loyaltyToggle"; text: "Accept loyalty cards"; checked: backend.setup.loyalty; onToggled: backend.setOption("loyalty", checked) }
            Label {
                Layout.fillWidth: true; wrapMode: Text.Wrap; color: Theme.muted
                text: backend.setup.useERPNext ? "Uses the customers and Loyalty Programs in ERPNext. Needs barista_app there, and the card's number in the customer's Loyalty Card field."
                    : "Cards and points are kept on this computer. Customers earn points on what they pay and can pay with them."
            }
            RowLayout {
                visible: loyalty.own
                Layout.fillWidth: true
                spacing: 10
                ColumnLayout { Layout.fillWidth: true; Layout.preferredWidth: 1; Caption { text: "Spend this much for 1 point" } Field { id: spend; Layout.fillWidth: true; text: backend.loyalty.rules.spend } }
                ColumnLayout { Layout.fillWidth: true; Layout.preferredWidth: 1; Caption { text: "1 point is worth" } Field { id: pointValue; Layout.fillWidth: true; text: backend.loyalty.rules.value } }
            }
            Label { visible: loyalty.own; Layout.fillWidth: true; wrapMode: Text.Wrap; color: Theme.muted; font.pixelSize: Theme.small; text: "Used by every register on this computer. Points already earned get the new worth too." }
            Label { id: rulesProblem; visible: text !== ""; color: Theme.bad; Layout.fillWidth: true; wrapMode: Text.Wrap }
            RowLayout {
                visible: loyalty.own
                Layout.topMargin: 6
                spacing: 8
                PosButton { text: "Save points"; onClicked: rulesProblem.text = backend.loyalty.setRules(spend.text, pointValue.text) }
                PosButton { text: "Cards"; onClicked: page.openData("cards") }
            }
        }

        Card {
            heading: "ERPNext"
            Toggle { objectName: "erpnextToggle"; text: "Use ERPNext"; checked: backend.setup.useERPNext; onToggled: backend.useERPNext(checked) }
            Label {
                Layout.fillWidth: true; wrapMode: Text.Wrap; color: Theme.muted
                text: backend.setup.useERPNext ? "Payment modes, taxes and currency come from the POS Profile once you press Sync ERPNext."
                    : "Off: this register uses the payment modes in Data, and the taxes and currency set here."
            }
            ColumnLayout {
                visible: backend.setup.useERPNext
                Layout.fillWidth: true
                spacing: parent.spacing
                Caption { text: "Address" }
                Field { id: url; Layout.fillWidth: true; text: backend.setup.siteUrl; placeholderText: "https://shop.example.com" }
                Label {
                    visible: /^http:\/\//i.test(url.text) && !/^http:\/\/(localhost|127(\.\d+){3}|\[::1\])(:\d+)?(\/|$)/i.test(url.text)
                    Layout.fillWidth: true; wrapMode: Text.Wrap; color: Theme.bad; font.pixelSize: Theme.small
                    text: "This address isn't encrypted. Others on the network could read your API key. Use https if you can."
                }
                Caption { text: "API key" }
                Field { id: key; Layout.fillWidth: true; text: backend.setup.apiKey }
                Caption { text: "API secret" }
                Field { id: secret; Layout.fillWidth: true; echoMode: TextInput.Password; placeholderText: backend.setup.apiKey ? "Leave empty to keep the saved secret" : "" }
                PosButton {
                    Layout.topMargin: 8
                    text: "Connect"; enabled: backend.busy === "" && url.text !== "" && key.text !== ""
                    onClicked: { backend.connectSite(url.text, key.text, secret.text); secret.clear() }
                }
                Caption { text: "POS Profile"; Layout.topMargin: 14 }
                Flow {
                    Layout.fillWidth: true
                    spacing: 8
                    Repeater {
                        model: backend.profiles
                        Chip {
                            required property string modelData
                            text: modelData; rest: Theme.raised
                            current: backend.setup.posProfile === modelData
                            onClicked: backend.setProfile(modelData)
                        }
                    }
                    Label { visible: backend.profiles.length === 0; text: "Connect to see your profiles." }
                }
                RowLayout {
                    Layout.topMargin: 10
                    spacing: 14
                    PosButton { text: "Sync ERPNext"; primary: true; enabled: backend.busy === "" && backend.setup.posProfile !== ""; onClicked: backend.getItems() }
                    Label { text: backend.busy || backend.catalogInfo; color: Theme.muted; Layout.fillWidth: true }
                }
                Toggle { Layout.topMargin: 6; text: "Submit invoices when sending sales"; checked: backend.setup.submitSales; onToggled: backend.setOption("submit_sales", checked) }
                Label { Layout.fillWidth: true; wrapMode: Text.Wrap; color: Theme.muted; font.pixelSize: Theme.small; text: "On: those whose totals match are submitted, including drafts sent earlier. Off: they stay drafts for someone to check." }
            }
        }

        RowLayout {
            Layout.alignment: Qt.AlignHCenter
            Label { text: "Barista POS " + Qt.application.version; color: Theme.muted; font.pixelSize: Theme.small }
            PosButton { text: "What's new"; plain: true; onClicked: page.whatsNew() }
        }
    }
}
