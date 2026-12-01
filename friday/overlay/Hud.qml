import QtQuick
import QtQuick.Window

Window {
    id: win
    width: 420
    height: 520
    visible: true
    color: "transparent"
    title: "Friday"
    flags: Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool

    property color accent: {
        switch (bridge.state) {
        case "listening": return "#35e0ff"
        case "thinking":  return "#ffb347"
        case "speaking":  return "#7dff9b"
        default:          return "#3a8dff"
        }
    }

    // Drag the window anywhere; right-click = STOP; double-click = quit.
    MouseArea {
        anchors.fill: parent
        acceptedButtons: Qt.LeftButton | Qt.RightButton
        onPressed: (mouse) => mouse.button === Qt.RightButton ? bridge.stop() : win.startSystemMove()
        onDoubleClicked: bridge.quit()
    }

    Item {
        id: core
        width: 300; height: 300
        anchors.horizontalCenter: parent.horizontalCenter
        y: 20

        // Outer rotating ring
        Canvas {
            id: ring1
            anchors.fill: parent
            property real angle: 0
            onAngleChanged: requestPaint()
            NumberAnimation on angle {
                from: 0; to: 360; loops: Animation.Infinite
                duration: bridge.state === "thinking" ? 2500 : 12000
            }
            onPaint: {
                var c = getContext("2d"); c.reset()
                c.translate(width / 2, height / 2)
                c.rotate(angle * Math.PI / 180)
                c.strokeStyle = win.accent; c.lineWidth = 3
                for (var i = 0; i < 4; i++) {
                    c.beginPath()
                    c.arc(0, 0, 140, i * Math.PI / 2, i * Math.PI / 2 + 1.1)
                    c.stroke()
                }
            }
        }

        // Inner counter-rotating ring
        Canvas {
            id: ring2
            anchors.fill: parent
            property real angle: 0
            onAngleChanged: requestPaint()
            NumberAnimation on angle {
                from: 360; to: 0; loops: Animation.Infinite
                duration: bridge.state === "thinking" ? 1800 : 8000
            }
            onPaint: {
                var c = getContext("2d"); c.reset()
                c.translate(width / 2, height / 2)
                c.rotate(angle * Math.PI / 180)
                c.strokeStyle = win.accent; c.lineWidth = 1.5
                c.setLineDash([6, 10])
                c.beginPath(); c.arc(0, 0, 118, 0, Math.PI * 2); c.stroke()
            }
        }

        // Pulsing core, scales with audio level
        Rectangle {
            anchors.centerIn: parent
            property real base: bridge.state === "idle" ? 0.55 : 0.7
            width: 150 * (base + bridge.level * 0.5)
            height: width; radius: width / 2
            color: "transparent"
            border.color: win.accent; border.width: 3
            opacity: 0.9
            Behavior on width { NumberAnimation { duration: 80 } }

            Rectangle {
                anchors.centerIn: parent
                width: parent.width * 0.55; height: width; radius: width / 2
                color: win.accent; opacity: 0.35
            }
        }
    }

    Text {
        anchors.top: core.bottom
        anchors.topMargin: 10
        anchors.horizontalCenter: parent.horizontalCenter
        text: "F.R.I.D.A.Y  //  " + bridge.state.toUpperCase()
        color: win.accent
        font.family: "monospace"; font.pixelSize: 16; font.letterSpacing: 2
    }

    Text {
        anchors.top: core.bottom
        anchors.topMargin: 50
        anchors.horizontalCenter: parent.horizontalCenter
        width: parent.width - 60
        horizontalAlignment: Text.AlignHCenter
        wrapMode: Text.WordWrap
        text: bridge.transcript
        color: "#d8ecff"
        font.family: "monospace"; font.pixelSize: 14
    }
}
