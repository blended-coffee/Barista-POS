import QtQuick
import QtQuick.Controls
import QtQuick.Dialogs
import QtQuick.Layouts
import "."

// Finished sales: find them, reprint them, save them to a file, send them to ERPNext.
RowLayout {
    id: screen
    readonly property var desk: backend.sales
    readonly property var f: desk.filters
    readonly property bool hospitality: backend.setup.industry === "hospitality"
    property int openId: 0
    readonly property var sale: (desk.rows, openId ? desk.detail(openId) : ({}))
    readonly property bool showing: sale.id !== undefined
    spacing: 0

    onVisibleChanged: if (visible) { openId = 0; desk.reload() }

    component Pick: Chip {
        property string key
        property string label
        readonly property string value: screen.f[key]
        current: value !== ""
        text: value === "" ? label : (screen.desk.choices(key).find(c => c.id === value) || { name: value }).name
        onClicked: { picker.key = key; picker.heading = label; picker.current = value; picker.options = screen.desk.choices(key); picker.open() }
    }

    ColumnLayout {
        Layout.fillWidth: true
        Layout.fillHeight: true
        Layout.margins: 20
        Layout.topMargin: 4
        spacing: 12

        RowLayout {
            Layout.fillWidth: true
            spacing: 8
            Repeater {
                model: [["today", "Today"], ["yesterday", "Yesterday"], ["week", "Last 7 days"], ["all", "All"]]
                Chip {
                    required property var modelData
                    text: modelData[1]
                    current: screen.f.period === modelData[0]
                    onClicked: screen.desk.setPeriod(modelData[0])
                }
            }
            Chip { text: screen.f.period === "" ? (screen.f.from || "…") + " to " + (screen.f.to || "…") : "Dates"; current: screen.f.period === ""; onClicked: dates.open() }
            Field {
                id: search
                Layout.fillWidth: true
                Layout.minimumWidth: 120
                placeholderText: "Receipt or customer"
                background: Rectangle { radius: Theme.radius; color: Theme.surface; border.width: search.activeFocus ? 2 : 0; border.color: Theme.accent }
                onTextEdited: screen.desk.setFilter("text", text)
            }
        }
        Flow {
            Layout.fillWidth: true
            spacing: 8
            Pick { key: "cashier"; label: "Cashier" }
            Pick { key: "mode"; label: "Payment" }
            Pick { key: "order_type"; label: "Type"; visible: screen.hospitality }
            Pick { key: "server"; label: "Server"; visible: screen.hospitality }
            Pick { key: "register"; label: "Register" }
            Pick { key: "sent"; label: "ERPNext"; visible: backend.setup.useERPNext }
        }

        Rectangle {
            Layout.fillWidth: true
            implicitHeight: 84
            radius: Theme.radius
            color: Theme.surface
            RowLayout {
                anchors.fill: parent
                anchors.leftMargin: 20; anchors.rightMargin: 14
                spacing: 12
                ColumnLayout {
                    Layout.fillWidth: true
                    spacing: 2
                    Label { text: screen.desk.summary.total; font.pixelSize: 24; font.weight: Font.Bold; Layout.fillWidth: true }
                    Label {
                        Layout.fillWidth: true
                        color: Theme.muted; font.pixelSize: Theme.small
                        text: [screen.desk.summary.count + (screen.desk.summary.count === 1 ? " sale" : " sales"),
                            ...screen.desk.summary.modes.map(m => m.mode + " " + m.amount)].join("   ")
                    }
                }
                PosButton { text: "Save JSON"; enabled: screen.desk.summary.count > 0; onClicked: { files.selectedFile = files.currentFolder + "/" + screen.desk.fileName; files.open() } }
                PosButton {
                    visible: backend.setup.useERPNext
                    text: "Send to ERPNext"; primary: true
                    readonly property int unsent: screen.desk.summary.unsent
                    readonly property int drafts: screen.desk.summary.drafts
                    enabled: backend.busy === "" && unsent + drafts > 0
                    onClicked: confirm.ask(unsent === 0
                        ? "Submit the invoices of " + drafts + (drafts === 1 ? " sale" : " sales") + " sent earlier, if they are still drafts?"
                        : "Send " + unsent + (unsent === 1 ? " sale" : " sales") + " to ERPNext as " + (backend.setup.submitSales ? "submitted" : "draft") + " invoices?"
                            + (drafts ? " Drafts sent earlier are submitted too." : ""),
                        "Send", () => screen.desk.sendToERPNext())
                }
            }
        }

        ListView {
            id: list
            Layout.fillWidth: true
            Layout.fillHeight: true
            clip: true; spacing: 6
            model: screen.desk.rows
            boundsBehavior: Flickable.StopAtBounds
            ScrollBar.vertical: ScrollBar { policy: ScrollBar.AsNeeded }
            footer: Label {
                visible: screen.desk.summary.more > 0
                height: visible ? 40 : 0; verticalAlignment: Text.AlignBottom
                color: Theme.muted; text: screen.desk.summary.more + " older sales aren't listed. Narrow the dates to see them."
            }
            delegate: AbstractButton {
                id: row
                required property var modelData
                width: ListView.view.width
                height: 60
                focusPolicy: Qt.TabFocus
                Accessible.name: modelData.receipt
                onClicked: screen.openId = modelData.id
                background: Rectangle {
                    radius: 12
                    color: row.down ? Theme.pressed : screen.openId === row.modelData.id ? Theme.occupied : Theme.surface
                    border.width: row.visualFocus ? 2 : 0; border.color: Theme.accent
                }
                contentItem: RowLayout {
                    spacing: 12
                    ColumnLayout {
                        Layout.leftMargin: 16; Layout.preferredWidth: 130; Layout.fillWidth: false
                        spacing: 1
                        Label { text: row.modelData.receipt; font.weight: Font.Medium; Layout.fillWidth: true }
                        Label { text: row.modelData.day + " " + row.modelData.time; color: Theme.muted; font.pixelSize: Theme.small; Layout.fillWidth: true }
                    }
                    Label { Layout.fillWidth: true; text: row.modelData.who }
                    Label { Layout.preferredWidth: 110; text: row.modelData.modes; color: Theme.muted }
                    Label {
                        Layout.preferredWidth: 50; font.pixelSize: Theme.small
                        text: row.modelData.state
                        color: row.modelData.state === "Sent" ? Theme.good : Theme.warn
                    }
                    Label { Layout.preferredWidth: 90; Layout.rightMargin: 16; horizontalAlignment: Text.AlignRight; text: row.modelData.total; font.weight: Font.Medium }
                }
            }
            Label { anchors.centerIn: parent; visible: list.count === 0; color: Theme.muted; text: "No sales match" }
        }
    }

    Rectangle {
        visible: screen.showing
        Layout.preferredWidth: 400
        Layout.fillHeight: true
        color: Theme.surface
        ColumnLayout {
            anchors.fill: parent
            anchors.margins: 20
            spacing: 10
            RowLayout {
                Layout.fillWidth: true
                Label { text: screen.sale.receipt || ""; font.pixelSize: Theme.title; font.weight: Font.DemiBold; Layout.fillWidth: true }
                PosButton { text: "Close"; plain: true; onClicked: screen.openId = 0 }
            }
            Label { text: screen.sale.when || ""; color: Theme.muted }
            Label { text: screen.sale.about || ""; color: Theme.muted; Layout.fillWidth: true; wrapMode: Text.Wrap }
            Flickable {
                Layout.fillWidth: true
                Layout.fillHeight: true
                contentHeight: body.height
                clip: true
                boundsBehavior: Flickable.StopAtBounds
                component Pair: RowLayout {
                    property string label
                    property string value
                    property bool strong: false
                    Layout.fillWidth: true
                    Label { text: parent.label; Layout.fillWidth: true; color: parent.strong ? Theme.ink : Theme.muted; font.weight: parent.strong ? Font.DemiBold : Font.Normal }
                    Label { text: parent.value; font.weight: parent.strong ? Font.DemiBold : Font.Normal }
                }
                ColumnLayout {
                    id: body
                    width: parent.width
                    spacing: 10
                    Repeater {
                        model: screen.sale.lines || []
                        ColumnLayout {
                            required property var modelData
                            Layout.fillWidth: true
                            spacing: 1
                            RowLayout {
                                Label { text: modelData.name; Layout.fillWidth: true; font.weight: Font.Medium }
                                Label { text: modelData.amount }
                            }
                            Label { text: modelData.detail; color: Theme.muted; font.pixelSize: Theme.small }
                        }
                    }
                    Rectangle { Layout.fillWidth: true; implicitHeight: 1; color: Theme.pressed }
                    Repeater { model: screen.sale.taxes || []; Pair { required property var modelData; label: modelData.label; value: modelData.amount } }
                    Pair { label: "Total"; value: screen.sale.total || ""; strong: true }
                    Repeater { model: screen.sale.payments || []; Pair { required property var modelData; label: modelData.label; value: modelData.amount } }
                    Pair { visible: !!screen.sale.change; label: "Change"; value: screen.sale.change || "" }
                    Pair { visible: !!screen.sale.unused; label: "Gift certificate, not used"; value: screen.sale.unused || "" }
                }
            }
            Label { visible: !!screen.sale.erpnext; text: "In ERPNext as " + screen.sale.erpnext; color: Theme.good; Layout.fillWidth: true }
            Label { visible: !!screen.sale.note; text: screen.sale.note || ""; color: Theme.warn; Layout.fillWidth: true; wrapMode: Text.Wrap; elide: Text.ElideNone }
            PosButton { visible: screen.sale.kitchen === true; Layout.fillWidth: true; text: "Print kitchen ticket"; onClicked: screen.desk.reprintKitchen(screen.sale.id) }
            PosButton { Layout.fillWidth: true; text: "Print receipt again"; onClicked: screen.desk.reprint(screen.sale.id) }
        }
    }

    ChoiceDialog { id: picker; property string key; onChosen: id => screen.desk.setFilter(key, id) }
    ConfirmDialog { id: confirm; no: "Cancel" }
    FileDialog {
        id: files
        fileMode: FileDialog.SaveFile
        defaultSuffix: "json"
        nameFilters: ["JSON (*.json)"]
        onAccepted: screen.desk.saveJson(selectedFile)
    }
    Dialog {
        id: dates
        onOpened: { from.text = screen.f.from; to.text = screen.f.to; wrong.text = ""; from.forceActiveFocus() }
        function apply() { wrong.text = screen.desk.setDates(from.text, to.text); if (wrong.text === "") close() }
        contentItem: ColumnLayout {
            spacing: 10
            Label { text: "Dates"; font.pixelSize: Theme.title; font.weight: Font.DemiBold }
            Label { text: "From"; color: Theme.muted; font.pixelSize: Theme.small }
            Field { id: from; Layout.fillWidth: true; placeholderText: "2026-12-01"; onAccepted: dates.apply() }
            Label { text: "To"; color: Theme.muted; font.pixelSize: Theme.small }
            Field { id: to; Layout.fillWidth: true; placeholderText: "2026-12-31"; onAccepted: dates.apply() }
            Label { id: wrong; visible: text !== ""; color: Theme.bad }
            PosButton { Layout.fillWidth: true; Layout.topMargin: 6; primary: true; text: "Show"; onClicked: dates.apply() }
        }
    }
}
