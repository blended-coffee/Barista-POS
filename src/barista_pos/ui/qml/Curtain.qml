import QtQuick
import "."

// Hides a change of colours: a picture of the old look is laid over `target`, then fades out.
Image {
    id: curtain
    property Item target
    property var look: null
    anchors.fill: parent
    z: 1000
    opacity: 0; visible: opacity > 0

    // Calls `then` once the picture covers the target, or at once if there is nothing to cover.
    function hold(then) {
        const ready = target.visible && target.width > 0 && target.Window.window && target.Window.window.visible
            && target.grabToImage(shot => {
                look = shot  // the picture only exists as long as this does
                source = shot.url
                opacity = 1
                then()
                lift.restart()
            })
        if (!ready) then()
    }
    NumberAnimation on opacity { id: lift; running: false; to: 0; duration: Theme.fade; easing.type: Easing.InOutQuad; onFinished: { curtain.source = ""; curtain.look = null } }
}
