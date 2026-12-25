import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "."

Flickable {
    id: page
    signal done()
    signal openData(string kind)
    readonly property bool hospitality: backend.setup.industry === "hospitality"
    contentHeight: cards.height + 40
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
                text: "Created " + backend.setup.createdAt + ". Everything on this page belongs to this register and is saved on this computer."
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
            heading: "Kitchen printer"
            visible: page.hospitality
            Flow {
                Layout.fillWidth: true
                spacing: 8
                Repeater {
                    model: [["", "None"], ["network", "Network"], ["system", "Installed printer"], ["device", "Linux USB"]]
                    Chip {
                        required property var modelData
                        text: modelData[1]; rest: Theme.raised
                        current: backend.setup.kitchenKind === modelData[0]
                        onClicked: backend.setKitchen(modelData[0], target.text, backend.setup.kitchenWidth)
                    }
                }
            }
            Caption {
                visible: target.visible
                text: ({ network: "Printer address", system: "Printer name, as shown by the operating system", device: "Device" })[backend.setup.kitchenKind] || ""
            }
            Field {
                id: target
                visible: backend.setup.kitchenKind !== ""
                Layout.fillWidth: true
                text: backend.setup.kitchenTarget
                placeholderText: ({ network: "192.168.1.50", system: "Kitchen", device: "/dev/usb/lp0" })[backend.setup.kitchenKind] || ""
                onEditingFinished: backend.setKitchen(backend.setup.kitchenKind, text, backend.setup.kitchenWidth)
            }
            RowLayout {
                visible: target.visible
                spacing: 8
                Chip { text: "80 mm paper"; rest: Theme.raised; current: backend.setup.kitchenWidth === 42; onClicked: backend.setKitchen(backend.setup.kitchenKind, target.text, 42) }
                Chip { text: "58 mm paper"; rest: Theme.raised; current: backend.setup.kitchenWidth === 32; onClicked: backend.setKitchen(backend.setup.kitchenKind, target.text, 32) }
                Item { Layout.fillWidth: true }
                PosButton { text: "Print test"; enabled: target.text !== ""; onClicked: { backend.setKitchen(backend.setup.kitchenKind, target.text, backend.setup.kitchenWidth); backend.floor.testKitchen() } }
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
                text: !taxes.own ? "These come from your POS Profile. Change them in ERPNext, then press Get items."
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
            heading: "ERPNext"
            Caption { text: "Address" }
            Field { id: url; Layout.fillWidth: true; text: backend.setup.siteUrl; placeholderText: "https://shop.example.com" }
            Label {
                visible: url.text.startsWith("http://")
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
                PosButton { text: "Get items"; primary: true; enabled: backend.busy === "" && backend.setup.posProfile !== ""; onClicked: backend.getItems() }
                Label { text: backend.busy || backend.catalogInfo; color: Theme.muted; Layout.fillWidth: true }
            }
        }
    }
}
