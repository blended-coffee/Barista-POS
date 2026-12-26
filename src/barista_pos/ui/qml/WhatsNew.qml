import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "."

// The change log: only what an update brought, or every version.
Dialog {
    id: dialog
    property var entries: []
    property bool updated: false
    function showUpdate() {
        const news = backend.news()
        if (visible || news.length === 0) return
        updated = true; entries = news; open()
    }
    function showAll() { updated = false; entries = backend.changeLog(); open() }
    width: 640
    onOpened: page.contentY = 0
    onClosed: backend.newsSeen()
    contentItem: ColumnLayout {
        spacing: 16
        Label { Layout.fillWidth: true; text: dialog.updated ? "Barista POS was updated" : "What's new"; font.pixelSize: 24; font.weight: Font.Bold }
        Flickable {
            id: page
            objectName: "whatsNewPage"
            Layout.fillWidth: true
            Layout.preferredHeight: Math.min(notes.height, dialog.parent ? dialog.parent.height - 260 : 400)
            contentHeight: notes.height
            clip: true
            boundsBehavior: Flickable.StopAtBounds
            ScrollBar.vertical: ScrollBar { policy: ScrollBar.AsNeeded }
            Column {
                id: notes
                width: page.width - 16
                spacing: 28
                Repeater {
                    model: dialog.entries
                    Text {
                        required property var modelData
                        width: notes.width
                        text: modelData.text; textFormat: Text.MarkdownText; wrapMode: Text.Wrap
                        color: Theme.ink; font.pixelSize: Theme.body; lineHeight: 1.15
                    }
                }
            }
        }
        PosButton { Layout.fillWidth: true; primary: true; text: "Close"; onClicked: dialog.close() }
    }
}
