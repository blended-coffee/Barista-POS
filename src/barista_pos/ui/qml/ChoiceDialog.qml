import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "."

// Pick one of `options` ({id, name, note}). With `addLabel`, a new one can be typed in.
Dialog {
    id: dialog
    property string heading
    property var options: []
    property var current
    property string emptyText: "Nothing to choose from yet."
    property string addLabel: ""
    property var add: null  // function(name) returning what's wrong, or ""
    signal chosen(var id)

    onOpened: { newName.text = ""; problem.text = ""; if (addLabel !== "" && options.length === 0) newName.forceActiveFocus() }
    function submit() {
        problem.text = dialog.add(newName.text)
        if (problem.text === "") dialog.close()
    }

    contentItem: ColumnLayout {
        spacing: 14
        Label { text: dialog.heading; font.pixelSize: Theme.title; font.weight: Font.DemiBold; Layout.fillWidth: true }
        Label { visible: dialog.options.length === 0 && dialog.addLabel === ""; text: dialog.emptyText; color: Theme.muted; Layout.fillWidth: true; wrapMode: Text.Wrap }
        ListView {
            visible: count > 0
            Layout.fillWidth: true
            implicitHeight: Math.min(contentHeight, 380)
            clip: true; spacing: 6
            model: dialog.options
            boundsBehavior: Flickable.StopAtBounds
            ScrollBar.vertical: ScrollBar { policy: ScrollBar.AsNeeded }
            delegate: PosButton {
                required property var modelData
                width: ListView.view.width
                implicitHeight: 54
                primary: dialog.current !== undefined && modelData.id === dialog.current
                text: modelData.name
                onClicked: { dialog.close(); dialog.chosen(modelData.id) }
                contentItem: RowLayout {
                    Label { text: parent.parent.modelData.name; font.weight: Font.Medium; color: parent.parent.primary ? Theme.accentInk : Theme.ink; Layout.fillWidth: true }
                    Label { text: parent.parent.modelData.note; color: parent.parent.primary ? Theme.accentInk : Theme.muted; font.pixelSize: Theme.small }
                }
            }
        }
        RowLayout {
            visible: dialog.addLabel !== ""
            Layout.fillWidth: true
            spacing: 8
            Field { id: newName; Layout.fillWidth: true; placeholderText: dialog.addLabel; onAccepted: if (text.trim()) dialog.submit() }
            PosButton { text: "Add"; primary: dialog.options.length === 0; enabled: newName.text.trim() !== ""; onClicked: dialog.submit() }
        }
        Label { id: problem; visible: text !== ""; color: Theme.bad; Layout.fillWidth: true; wrapMode: Text.Wrap }
    }
}
