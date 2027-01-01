import QtQuick
import QtQuick.Controls
import QtQuick.Dialogs
import QtQuick.Layouts
import "."

RowLayout {
    id: screen
    readonly property var editor: backend.data
    readonly property var kinds: editor.kinds(backend.setup.industry === "hospitality")
    property string kind: "items"
    readonly property var spec: kinds.find(k => k.key === kind) || kinds[0]
    property bool editing: false
    property string recordId: ""
    property var values: ({})
    property var formFields: []
    property string problem: ""
    readonly property bool locked: values.locked === true
    spacing: 0

    function show(name) { kind = name; editing = false; search.text = ""; editor.show(name, "") }
    function edit(id) {
        recordId = id; problem = ""
        values = editor.load(id)
        formFields = []
        formFields = editor.fields(kind)
        editing = true
    }
    function save() {
        problem = editor.save(recordId, values)
        if (problem === "") editing = false
    }
    onVisibleChanged: if (visible) show(kinds.some(k => k.key === kind) ? kind : "items")

    ColumnLayout {
        Layout.preferredWidth: 150
        Layout.maximumWidth: 150
        Layout.fillHeight: true
        Layout.margins: 20
        Layout.topMargin: 4
        spacing: 6
        Repeater {
            model: screen.kinds
            Chip {
                required property var modelData
                Layout.fillWidth: true
                text: modelData.label
                rest: "transparent"
                align: Text.AlignLeft
                current: screen.kind === modelData.key
                onClicked: screen.show(modelData.key)
            }
        }
        Item { Layout.fillHeight: true }
    }

    ColumnLayout {
        Layout.fillWidth: true
        Layout.fillHeight: true
        Layout.margins: 20
        Layout.topMargin: 4
        Layout.leftMargin: 0
        spacing: 12
        RowLayout {
            Layout.fillWidth: true
            spacing: 10
            Field {
                id: search
                Layout.fillWidth: true
                placeholderText: "Search " + screen.spec.label.toLowerCase()
                background: Rectangle { radius: Theme.radius; color: Theme.surface; border.width: search.activeFocus ? 2 : 0; border.color: Theme.accent }
                onTextEdited: screen.editor.show(screen.kind, text)
            }
            PosButton { text: "Add " + screen.spec.one; primary: !screen.editing; onClicked: screen.edit("") }
        }
        Label {
            visible: screen.kind === "modes" && backend.setup.fromERPNext
            Layout.fillWidth: true; wrapMode: Text.Wrap; color: Theme.muted
            text: "Sales use the payment methods of your POS Profile. Local ones are used when ERPNext is off in Setup."
        }
        Label {
            visible: screen.kind === "cards"
            Layout.fillWidth: true; wrapMode: Text.Wrap; color: Theme.muted
            text: backend.setup.useERPNext ? "With ERPNext on, cards and points are those of its customers. The ones here are used when it is off."
                : !backend.setup.loyalty ? "Turn on loyalty cards in Setup to use these." : "New cards can also be registered during a payment."
        }
        ListView {
            id: list
            Layout.fillWidth: true
            Layout.fillHeight: true
            clip: true; spacing: 6
            model: screen.editor.rows
            boundsBehavior: Flickable.StopAtBounds
            ScrollBar.vertical: ScrollBar { policy: ScrollBar.AsNeeded }
            delegate: AbstractButton {
                id: row
                required property var modelData
                readonly property bool current: screen.editing && screen.recordId === modelData.id
                width: ListView.view.width
                height: 60
                focusPolicy: Qt.TabFocus
                Accessible.name: modelData.name
                onClicked: screen.edit(modelData.id)
                background: Rectangle {
                    radius: 12
                    color: row.down ? Theme.pressed : row.current ? Theme.occupied : Theme.surface
                    border.width: row.visualFocus ? 2 : 0; border.color: Theme.accent
                }
                contentItem: RowLayout {
                    spacing: 14
                    opacity: row.modelData.active ? 1 : 0.55
                    Label { Layout.leftMargin: 16; Layout.fillWidth: true; text: row.modelData.name; font.weight: Font.Medium }
                    Label { Layout.preferredWidth: screen.kind === "cards" ? 360 : 150; text: row.modelData.note; color: Theme.muted }
                    Label { visible: screen.kind === "items"; Layout.preferredWidth: 90; horizontalAlignment: Text.AlignRight; text: row.modelData.price || "No price" }
                    Label {
                        Layout.preferredWidth: 90; Layout.rightMargin: 16; horizontalAlignment: Text.AlignRight
                        font.pixelSize: Theme.small; color: Theme.muted
                        text: row.modelData.active ? row.modelData.source : "Inactive"
                    }
                }
            }
            Label {
                anchors.centerIn: parent
                visible: list.count === 0
                color: Theme.muted
                text: search.text ? "Nothing matches “" + search.text + "”" : "No " + screen.spec.label.toLowerCase() + " yet"
            }
        }
    }

    Rectangle {
        visible: screen.editing
        Layout.preferredWidth: 400
        Layout.fillHeight: true
        color: Theme.surface
        ColumnLayout {
            anchors.fill: parent
            anchors.margins: 20
            spacing: 12
            RowLayout {
                Layout.fillWidth: true
                Label { Layout.fillWidth: true; text: (screen.recordId ? "Edit " : "Add ") + screen.spec.one; font.pixelSize: Theme.title; font.weight: Font.DemiBold }
                PosButton { text: "Close"; plain: true; onClicked: screen.editing = false }
            }
            Label { visible: screen.locked; Layout.fillWidth: true; wrapMode: Text.Wrap; color: Theme.muted; text: "This comes from ERPNext. Change it there, then press Sync ERPNext." }
            Flickable {
                Layout.fillWidth: true
                Layout.fillHeight: true
                contentHeight: form.height
                clip: true
                boundsBehavior: Flickable.StopAtBounds
                ColumnLayout {
                    id: form
                    width: parent.width
                    spacing: 6
                    Repeater {
                        model: screen.formFields
                        ColumnLayout {
                            id: entry
                            required property var modelData
                            required property int index
                            property string value: screen.values[modelData.key] ?? ""
                            readonly property bool editable: !screen.locked && !(modelData.fixed && screen.recordId !== "")
                            function set(v) { value = v; screen.values[modelData.key] = v }
                            Layout.fillWidth: true
                            spacing: 6
                            Label { text: entry.modelData.label + (entry.modelData.required ? "" : " (optional)"); color: Theme.muted; font.pixelSize: Theme.small; Layout.topMargin: 6 }
                            Field {
                                visible: ["text", "money", "number", "pin"].includes(entry.modelData.kind)
                                Layout.fillWidth: true
                                enabled: entry.editable
                                opacity: enabled ? 1 : 0.6
                                echoMode: entry.modelData.kind === "pin" ? TextInput.Password : TextInput.Normal
                                Component.onCompleted: { text = entry.value; if (entry.index === 0 && entry.editable) forceActiveFocus() }
                                onTextEdited: entry.set(text)
                                onAccepted: screen.save()
                            }
                            PosButton {
                                visible: entry.modelData.kind === "choice"
                                Layout.fillWidth: true
                                enabled: entry.editable
                                readonly property var options: visible ? (backend.data.rows, screen.editor.choices(entry.modelData.key)) : []
                                text: { const o = options.find(o => o.id === entry.value); return o ? o.name : entry.value || "Choose" }
                                onClicked: { picker.entry = entry; picker.heading = entry.modelData.label; picker.current = entry.value; picker.options = options; picker.open() }
                            }
                            PosButton {
                                visible: entry.modelData.kind === "picture"
                                Layout.fillWidth: true
                                enabled: entry.editable
                                text: entry.value ? "Change picture" : "Choose picture"
                                onClicked: { files.entry = entry; files.open() }
                            }
                        }
                    }
                }
            }
            Label { visible: text !== ""; text: screen.problem; color: Theme.bad; Layout.fillWidth: true; wrapMode: Text.Wrap }
            RowLayout {
                visible: !screen.locked
                Layout.fillWidth: true
                spacing: 8
                PosButton {
                    visible: screen.recordId !== ""
                    text: screen.values.active === "0" ? "Activate" : "Deactivate"
                    onClicked: { screen.problem = screen.editor.setActive(screen.recordId, screen.values.active === "0"); if (screen.problem === "") screen.editing = false }
                }
                PosButton {
                    visible: screen.recordId !== ""; text: "Delete"; plain: true
                    onClicked: confirm.ask("Delete " + screen.values.name + "?", "Delete", () => {
                        screen.problem = screen.editor.remove(screen.recordId)
                        if (screen.problem === "") screen.editing = false
                    })
                }
                PosButton { Layout.fillWidth: true; primary: true; text: "Save"; onClicked: screen.save() }
            }
        }
    }
    ConfirmDialog { id: confirm }
    ChoiceDialog {
        id: picker
        property var entry
        emptyText: "Add one first, using the list on the left."
        onChosen: id => entry.set(id)
    }
    FileDialog {
        id: files
        property var entry
        nameFilters: ["Pictures (*.png *.jpg *.jpeg *.webp *.svg)"]
        onAccepted: { const image = screen.editor.addPicture(selectedFile); if (image) entry.set(image) }
    }
}
