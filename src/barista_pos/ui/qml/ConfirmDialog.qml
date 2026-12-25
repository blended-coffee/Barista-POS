import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "."

Dialog {
    id: dialog
    property string question
    property string yes: "Yes"
    property string no: "Keep"
    property var action: null
    function ask(text, label, then) { question = text; yes = label; action = then; open() }
    contentItem: ColumnLayout {
        spacing: 20
        Label { Layout.fillWidth: true; text: dialog.question; font.pixelSize: 18; font.weight: Font.Medium; wrapMode: Text.Wrap; elide: Text.ElideNone }
        RowLayout {
            Layout.fillWidth: true
            spacing: 10
            PosButton { Layout.fillWidth: true; Layout.preferredWidth: 1; text: dialog.no; onClicked: dialog.close() }
            PosButton { Layout.fillWidth: true; Layout.preferredWidth: 1; primary: true; text: dialog.yes; onClicked: { dialog.close(); dialog.action() } }
        }
    }
}
