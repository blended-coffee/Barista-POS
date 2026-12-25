pragma Singleton
import QtQuick

QtObject {
    property bool dark: false

    readonly property color page: dark ? "#11131a" : "#eef0f5"
    readonly property color surface: dark ? "#1b1e28" : "#ffffff"
    readonly property color raised: dark ? "#282c39" : "#eef0f5"
    readonly property color pressed: dark ? "#343949" : "#dfe3ec"
    readonly property color ink: dark ? "#f1f2f7" : "#161a2b"
    readonly property color muted: dark ? "#a3a9bd" : "#5b6279"
    readonly property color accent: dark ? "#93a5ff" : "#2b45d4"
    readonly property color accentPressed: dark ? "#7d91f5" : "#2036ad"
    readonly property color accentInk: dark ? "#11152e" : "#ffffff"
    readonly property color good: dark ? "#5fd39a" : "#14794a"
    readonly property color bad: dark ? "#ff9388" : "#b3261e"
    readonly property color warn: dark ? "#f0b75e" : "#8a5200"
    readonly property color occupied: dark ? "#2a3256" : "#dbe1fb"
    readonly property color scrim: dark ? "#b0080a10" : "#80161a2b"

    readonly property int gap: 16
    readonly property int radius: 14
    readonly property int control: 48

    readonly property int small: 13
    readonly property int body: 15
    readonly property int title: 20
    readonly property int hero: 40
    readonly property int quick: 150
    readonly property int fade: 260  // between light and dark
    readonly property real picture: dark ? 0.82 : 1  // photos are made for light pages
    readonly property var digits: ({ "tnum": 1 })
}
