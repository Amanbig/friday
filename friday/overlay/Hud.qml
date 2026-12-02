import QtQuick
import QtQuick.Controls

ApplicationWindow {
    id: win
    width: 420
    height: 620
    visible: true
    color: "transparent"
    title: "Friday"
    flags: Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool
    background: Item {}

    // Dark palette so menus and the text box match the HUD.
    palette.window: "#0b1a2e"
    palette.windowText: "#d8ecff"
    palette.base: "#0b1a2e"
    palette.text: "#d8ecff"
    palette.button: "#12294a"
    palette.buttonText: "#d8ecff"
    palette.highlight: "#1d4f91"
    palette.highlightedText: "#ffffff"
    palette.placeholderText: "#6f8fb0"

    // Text bar: "always" shows it, "hotkey" shows it on the shortcut (or from the menu), "hidden" never.
    property bool barShown: bridge.textBarMode === "always"

    function toggleBar() {
        if (bridge.textBarMode === "hidden") return
        if (bridge.textBarMode === "always") {
            requestActivate()
            input.forceActiveFocus()
            return
        }
        barShown = !barShown
        if (barShown) {
            requestActivate()
            input.forceActiveFocus()
        }
    }

    property color accent: {
        switch (bridge.state) {
        case "listening": return "#35e0ff"
        case "thinking":  return "#ffb347"
        case "speaking":  return "#7dff9b"
        default:          return "#3a8dff"
        }
    }

    // Drag to move. Right-click opens the menu.
    MouseArea {
        anchors.fill: parent
        acceptedButtons: Qt.LeftButton | Qt.RightButton
        onPressed: (mouse) => {
            if (mouse.button === Qt.RightButton)
                menu.popup(mouse.x, mouse.y)
            else
                win.startSystemMove()
        }
    }

    Menu {
        id: menu
        MenuItem { text: "Settings..."; onTriggered: settings.open() }
        MenuItem {
            text: "Type a command"
            enabled: bridge.textBarMode !== "hidden"
            onTriggered: { if (win.barShown && bridge.textBarMode === "hotkey") return; win.toggleBar() }
        }
        MenuItem { text: "Stop"; onTriggered: bridge.stop() }
        MenuSeparator {}
        MenuItem { text: "Quit Friday"; onTriggered: bridge.quit() }
    }

    SettingsWindow { id: settings; objectName: "settingsWindow" }
    Connections {
        target: bridge
        function onOpenSettingsRequested() { settings.open() }
        function onToggleTextBarRequested() { win.toggleBar() }
        function onTextBarModeChanged() { win.barShown = (bridge.textBarMode === "always") }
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
        id: stateLabel
        anchors.top: core.bottom
        anchors.topMargin: 10
        anchors.horizontalCenter: parent.horizontalCenter
        text: "F.R.I.D.A.Y  //  " + bridge.state.toUpperCase()
        color: win.accent
        font.family: "monospace"; font.pixelSize: 16; font.letterSpacing: 2
    }

    Text {
        id: transcript
        objectName: "transcriptText"
        anchors.top: stateLabel.bottom
        anchors.topMargin: 16
        anchors.horizontalCenter: parent.horizontalCenter
        width: parent.width - 60
        height: 96
        horizontalAlignment: Text.AlignHCenter
        wrapMode: Text.WordWrap
        maximumLineCount: 4
        elide: Text.ElideRight
        text: bridge.transcript
        color: "#d8ecff"
        font.family: "monospace"; font.pixelSize: 14
        Behavior on opacity { NumberAnimation { duration: 700 } }
    }

    // Old text fades out a few seconds after Friday goes idle, so nothing stays stuck on screen.
    Timer {
        id: fadeTimer
        objectName: "fadeTimer"
        interval: 8000
        onTriggered: transcript.opacity = 0
    }
    Connections {
        target: bridge
        function onTranscriptChanged() {
            transcript.opacity = 1
            if (bridge.state === "idle") fadeTimer.restart()
        }
        function onStateChanged() {
            if (bridge.state === "idle") fadeTimer.restart()
            else { fadeTimer.stop(); transcript.opacity = 1 }
        }
    }

    // Errors show here for a few seconds. Details are in the log file.
    Rectangle {
        id: errorBanner
        visible: bridge.error !== ""
        anchors.horizontalCenter: parent.horizontalCenter
        anchors.bottom: parent.bottom
        anchors.bottomMargin: input.visible ? 74 : 24
        width: parent.width - 48
        height: errorText.implicitHeight + 16
        radius: 8
        color: "#cc3a0f16"
        border.color: "#ff6b6b"; border.width: 1

        Text {
            id: errorText
            anchors.fill: parent
            anchors.margins: 8
            text: bridge.error
            wrapMode: Text.WordWrap
            color: "#ffb4b4"
            font.family: "monospace"; font.pixelSize: 12
        }
        MouseArea { anchors.fill: parent; onClicked: bridge.clearError() }
    }
    Timer {
        id: errorTimer
        interval: 12000
        onTriggered: bridge.clearError()
    }
    Connections {
        target: bridge
        function onErrorChanged() { if (bridge.error !== "") errorTimer.restart() }
    }

    TextField {
        id: input
        objectName: "input"
        visible: win.barShown && bridge.textBarMode !== "hidden"
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.bottom: parent.bottom
        anchors.margins: 24
        height: 40
        placeholderText: "Type a command, or say \"Friday\"..."
        color: "#d8ecff"
        placeholderTextColor: "#6f8fb0"
        selectionColor: "#1d4f91"
        font.family: "monospace"; font.pixelSize: 14
        leftPadding: 12; rightPadding: 12
        background: Rectangle {
            radius: 8
            color: "#cc0b1a2e"
            border.width: 1
            border.color: input.activeFocus ? win.accent : "#2a4466"
        }
        onAccepted: {
            bridge.submit(text)
            text = ""
            if (bridge.textBarMode === "hotkey") win.barShown = false
        }
        Keys.onEscapePressed: {
            text = ""
            focus = false
            if (bridge.textBarMode === "hotkey") win.barShown = false
        }
    }
}
