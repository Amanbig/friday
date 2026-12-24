import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import QtQuick.Shapes

ApplicationWindow {
    id: win
    readonly property string hudStyle: bridge.hudStyle || "reactor"
    readonly property bool isReactor: hudStyle === "reactor"
    readonly property bool isOrb: hudStyle === "orb"
    readonly property bool isCompact: hudStyle === "compact"
    readonly property bool isMinimal: hudStyle === "minimal"
    readonly property bool showBar: win.barShown && bridge.textBarMode !== "hidden"
    readonly property string displayName: bridge.assistantName || "F.R.I.D.A.Y"
    readonly property string statusPillText: {
        var n = bridge.showName ? displayName : ""
        var s = bridge.showState ? bridge.state.toUpperCase() : ""
        if (n !== "" && s !== "") return n + "  \u00b7  " + s
        return n !== "" ? n : s
    }

    width: isReactor ? 420 : (isOrb ? 300 : (isCompact ? 400 : 370))
    height: isReactor ? 560 : (isOrb ? 390 : (isCompact ? 168 : 112))
    visible: true
    color: "transparent"
    title: "Friday"
    flags: Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool
    background: Item {}

    // Dark palette so menus and controls match the HUD.
    palette.window: "#081424"
    palette.windowText: "#e2f0ff"
    palette.base: "#0c1c33"
    palette.text: "#e2f0ff"
    palette.button: "#142c4d"
    palette.buttonText: "#e2f0ff"
    palette.highlight: "#2563c4"
    palette.highlightedText: "#ffffff"
    palette.placeholderText: "#6282a6"

    // Text bar: "always" shows it, "hotkey" shows it on the shortcut (or from the menu), "hidden" never.
    property bool barShown: bridge.textBarMode === "always"
    property bool hudHovered: hoverArea.containsMouse || input.activeFocus
                              || gearMouse.containsMouse || stopMouse.containsMouse || quitMouse.containsMouse
    property bool _manualDrag: false
    property real _dragStartX: 0
    property real _dragStartY: 0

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

    function sendCommand() {
        if (input.text.trim() !== "") {
            bridge.submit(input.text)
            input.text = ""
            if (bridge.textBarMode === "hotkey") win.barShown = false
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
    Behavior on accent { ColorAnimation { duration: 400 } }

    // Drag to move (native system move with manual x/y fallback for Windows/VMs). Right-click opens menu.
    MouseArea {
        id: hoverArea
        anchors.fill: parent
        hoverEnabled: true
        acceptedButtons: Qt.LeftButton | Qt.RightButton
        onPressed: function (mouse) {
            if (mouse.button === Qt.RightButton) {
                menu.popup(mouse.x, mouse.y)
            } else if (win.startSystemMove()) {
                win._manualDrag = false
            } else {
                win._manualDrag = true
                win._dragStartX = mouse.x
                win._dragStartY = mouse.y
            }
        }
        onPositionChanged: function (mouse) {
            if (pressed && win._manualDrag) {
                win.x += mouse.x - win._dragStartX
                win.y += mouse.y - win._dragStartY
            }
        }
        onReleased: win._manualDrag = false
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

    // ---- Surface backdrop for Compact & Minimal styles --------------------------------------------
    Rectangle {
        visible: win.isCompact || win.isMinimal
        anchors.fill: parent
        anchors.margins: 4
        radius: win.isMinimal ? 20 : 14
        color: "#e6081424"
        border.width: 1
        border.color: Qt.rgba(win.accent.r, win.accent.g, win.accent.b, 0.42)
    }

    // ---- Style 1: Full Arc Reactor ----------------------------------------------------------------
    Reactor {
        id: core
        visible: win.isReactor
        anchors.horizontalCenter: parent.horizontalCenter
        y: 8
        accent: win.accent
        state: bridge.state
        level: bridge.level
    }

    // ---- Style 2: Minimalist Glowing Orb ----------------------------------------------------------
    Item {
        id: orbView
        visible: win.isOrb
        anchors.horizontalCenter: parent.horizontalCenter
        y: 16
        width: 180
        height: 180

        property real breath: 1.0
        SequentialAnimation on breath {
            running: orbView.visible
            loops: Animation.Infinite
            NumberAnimation { to: 1.07; duration: bridge.state === "idle" ? 2200 : 750; easing.type: Easing.InOutSine }
            NumberAnimation { to: 0.94; duration: bridge.state === "idle" ? 2200 : 750; easing.type: Easing.InOutSine }
        }

        // Outer soft halo
        Shape {
            anchors.fill: parent
            ShapePath {
                strokeWidth: -1
                fillGradient: RadialGradient {
                    centerX: 90; centerY: 90; centerRadius: 88
                    focalX: 90; focalY: 90
                    GradientStop { position: 0.0; color: Qt.rgba(win.accent.r, win.accent.g, win.accent.b, 0.42 + bridge.level * 0.35) }
                    GradientStop { position: 0.55; color: Qt.rgba(win.accent.r, win.accent.g, win.accent.b, 0.14) }
                    GradientStop { position: 1.0; color: Qt.rgba(win.accent.r, win.accent.g, win.accent.b, 0.0) }
                }
                PathAngleArc { centerX: 90; centerY: 90; radiusX: 88; radiusY: 88; startAngle: 0; sweepAngle: 360 }
            }
        }
        // Thin clean ring
        Rectangle {
            anchors.centerIn: parent
            width: (116 + bridge.level * 20) * orbView.breath
            height: width
            radius: width / 2
            color: "transparent"
            border.width: 1.5
            border.color: Qt.rgba(win.accent.r, win.accent.g, win.accent.b, 0.55)
            Behavior on width { NumberAnimation { duration: 100 } }
        }
        // Luminous core sphere
        Rectangle {
            anchors.centerIn: parent
            width: (78 + bridge.level * 24) * orbView.breath
            height: width
            radius: width / 2
            Behavior on width { NumberAnimation { duration: 90 } }
            gradient: Gradient {
                GradientStop { position: 0.0; color: Qt.rgba(1, 1, 1, 0.92) }
                GradientStop { position: 0.45; color: win.accent }
                GradientStop { position: 1.0; color: Qt.rgba(win.accent.r, win.accent.g, win.accent.b, 0.35) }
            }
        }
    }

    // ---- Compact / Minimal mini indicator dot/orb -------------------------------------------------
    RowLayout {
        id: compactHeader
        visible: win.isCompact || win.isMinimal
        anchors.top: parent.top
        anchors.left: parent.left
        anchors.right: quickActions.left
        anchors.topMargin: win.isMinimal ? 14 : 16
        anchors.leftMargin: 18
        anchors.rightMargin: 8
        spacing: 10

        Rectangle {
            Layout.preferredWidth: win.isMinimal ? 12 : 28
            Layout.preferredHeight: win.isMinimal ? 12 : 28
            radius: width / 2
            color: win.accent
            border.width: win.isMinimal ? 0 : 2
            border.color: Qt.rgba(1, 1, 1, 0.4)
            SequentialAnimation on opacity {
                running: (win.isCompact || win.isMinimal) && bridge.state !== "idle"
                loops: Animation.Infinite
                NumberAnimation { to: 0.35; duration: 450 }
                NumberAnimation { to: 1.0; duration: 450 }
            }
        }

        ColumnLayout {
            Layout.fillWidth: true
            spacing: 1
            Text {
                visible: win.statusPillText !== ""
                text: win.statusPillText
                color: win.accent
                font.family: bridge.monoFont
                font.pixelSize: win.isMinimal ? 10 : 11
                font.weight: Font.DemiBold
                font.letterSpacing: 1.4
            }
            Text {
                visible: win.isCompact && bridge.showTranscript && bridge.transcript !== ""
                Layout.fillWidth: true
                text: bridge.transcript
                color: "#d8ecff"
                font.family: bridge.monoFont
                font.pixelSize: 11
                elide: Text.ElideRight
                maximumLineCount: 1
            }
            Text {
                visible: win.isMinimal && bridge.showUsage && bridge.usageSummary !== ""
                Layout.fillWidth: true
                text: bridge.usageSummary
                color: "#6f9fd1"
                font.family: bridge.monoFont
                font.pixelSize: 9
                elide: Text.ElideRight
            }
        }
    }

    // ---- Floating quick-action pills --------------------------------------------------------------
    Row {
        id: quickActions
        anchors.top: parent.top
        anchors.right: parent.right
        anchors.topMargin: (win.isCompact || win.isMinimal) ? 14 : 12
        anchors.rightMargin: (win.isCompact || win.isMinimal) ? 16 : 20
        spacing: 6
        opacity: (win.hudHovered || bridge.state !== "idle" || win.isCompact || win.isMinimal) ? 0.95 : 0.0
        Behavior on opacity { NumberAnimation { duration: 180 } }

        Rectangle {
            visible: bridge.state !== "idle"
            width: 48; height: 24; radius: 12
            color: stopMouse.containsMouse ? "#aa8c2430" : "#cc081424"
            border.width: 1; border.color: "#ff6b6b"
            Text { anchors.centerIn: parent; text: "STOP"; color: "#ffb8b8"; font.pixelSize: 10; font.weight: Font.Bold; font.letterSpacing: 1 }
            MouseArea {
                id: stopMouse; anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor
                onClicked: bridge.stop()
            }
        }
        Rectangle {
            width: 26; height: 24; radius: 12
            color: gearMouse.containsMouse ? "#dd18345c" : "#cc081424"
            border.width: 1; border.color: Qt.rgba(win.accent.r, win.accent.g, win.accent.b, 0.45)
            Text { anchors.centerIn: parent; text: "\u2699"; color: "#cfe4ff"; font.pixelSize: 13 }
            MouseArea {
                id: gearMouse; anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor
                onClicked: settings.open()
            }
        }
        Rectangle {
            width: 24; height: 24; radius: 12
            color: quitMouse.containsMouse ? "#cc8c2430" : "#cc081424"
            border.width: 1; border.color: "#2b466b"
            Text { anchors.centerIn: parent; text: "\u00d7"; color: quitMouse.containsMouse ? "#ffffff" : "#8fb4dd"; font.pixelSize: 14 }
            MouseArea {
                id: quitMouse; anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor
                onClicked: bridge.quit()
            }
        }
    }

    // ---- State Pill (Reactor & Orb styles) --------------------------------------------------------
    Rectangle {
        id: statePill
        objectName: "statePill"
        visible: (win.isReactor || win.isOrb) && win.statusPillText !== ""
        anchors.top: win.isReactor ? core.bottom : orbView.bottom
        anchors.topMargin: 4
        anchors.horizontalCenter: parent.horizontalCenter
        width: stateRow.implicitWidth + 24
        height: 28
        radius: 14
        color: "#cc081424"
        border.width: 1
        border.color: Qt.rgba(win.accent.r, win.accent.g, win.accent.b, 0.5)

        Row {
            id: stateRow
            anchors.centerIn: parent
            spacing: 8
            Rectangle {
                width: 7; height: 7; radius: 4
                anchors.verticalCenter: parent.verticalCenter
                color: win.accent
                SequentialAnimation on opacity {
                    running: (win.isReactor || win.isOrb) && bridge.state !== "idle"
                    loops: Animation.Infinite
                    NumberAnimation { to: 0.3; duration: 450 }
                    NumberAnimation { to: 1.0; duration: 450 }
                }
            }
            Text {
                text: win.statusPillText
                color: win.accent
                font.family: bridge.monoFont
                font.pixelSize: 12
                font.weight: Font.DemiBold
                font.letterSpacing: 1.8
            }
        }
    }

    // ---- Frosted Transcript Card (Reactor & Orb) --------------------------------------------------
    Rectangle {
        id: transcriptCard
        visible: (win.isReactor || win.isOrb) && bridge.showTranscript && opacity > 0.02
        anchors.top: statePill.visible ? statePill.bottom : (win.isReactor ? core.bottom : orbView.bottom)
        anchors.topMargin: 10
        anchors.horizontalCenter: parent.horizontalCenter
        width: parent.width - 36
        height: Math.min(win.isOrb ? 74 : 104, Math.max(40, transcript.implicitHeight + 18))
        radius: 10
        color: "#cc081424"
        border.width: 1
        border.color: Qt.rgba(win.accent.r, win.accent.g, win.accent.b, 0.28)
        opacity: bridge.transcript !== "" ? transcript.opacity : 0
        Behavior on opacity { NumberAnimation { duration: 400 } }

        Text {
            id: transcript
            objectName: "transcriptText"
            anchors.fill: parent
            anchors.margins: 9
            horizontalAlignment: Text.AlignHCenter
            verticalAlignment: Text.AlignVCenter
            wrapMode: Text.WordWrap
            maximumLineCount: win.isOrb ? 3 : 4
            elide: Text.ElideRight
            text: bridge.transcript
            color: "#e2f0ff"
            font.family: bridge.monoFont
            font.pixelSize: win.isOrb ? 11 : 13
            Behavior on opacity { NumberAnimation { duration: 700 } }
        }
    }

    // Live token / cache / routing efficiency pill.
    Rectangle {
        id: usagePill
        anchors.top: transcriptCard.visible ? transcriptCard.bottom : (statePill.visible ? statePill.bottom : (win.isReactor ? core.bottom : orbView.bottom))
        anchors.topMargin: 6
        anchors.horizontalCenter: parent.horizontalCenter
        width: Math.min(parent.width - 48, usageLbl.implicitWidth + 18)
        height: 20
        radius: 10
        color: "#b806101e"
        border.width: 1
        border.color: "#1c3859"
        visible: (win.isReactor || win.isOrb) && bridge.showUsage && bridge.usageSummary !== "" && (!bridge.showTranscript || transcriptCard.visible)
        opacity: bridge.showTranscript ? transcriptCard.opacity * 0.9 : 0.9

        Text {
            id: usageLbl
            anchors.centerIn: parent
            text: bridge.usageSummary
            color: "#76a8dc"
            font.family: bridge.monoFont
            font.pixelSize: 10
            elide: Text.ElideRight
        }
    }

    // Compact-style live usage line tucked above the input bar.
    Text {
        visible: win.isCompact && bridge.showUsage && bridge.usageSummary !== ""
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.bottom: inputWrap.top
        anchors.leftMargin: 18
        anchors.rightMargin: 18
        anchors.bottomMargin: 4
        text: bridge.usageSummary
        color: "#6b9bd0"
        font.family: bridge.monoFont
        font.pixelSize: 10
        elide: Text.ElideRight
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
        anchors.bottomMargin: win.showBar ? (win.isMinimal ? 56 : 70) : 18
        width: parent.width - 32
        height: errorText.implicitHeight + 14
        radius: 9
        color: "#e0360f16"
        border.color: "#ff6b6b"
        border.width: 1

        Text {
            id: errorText
            anchors.fill: parent
            anchors.margins: 7
            text: bridge.error
            wrapMode: Text.WordWrap
            color: "#ffc0c0"
            font.family: bridge.monoFont
            font.pixelSize: 11
        }
        MouseArea { anchors.fill: parent; cursorShape: Qt.PointingHandCursor; onClicked: bridge.clearError() }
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

    // ---- Command Bar (shared across all 4 styles) -------------------------------------------------
    Rectangle {
        id: inputWrap
        visible: win.showBar
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.bottom: parent.bottom
        anchors.margins: win.isMinimal ? 12 : (win.isCompact ? 14 : 18)
        height: win.isMinimal ? 34 : (win.isCompact ? 38 : 44)
        radius: win.isMinimal ? 10 : 11
        color: (win.isCompact || win.isMinimal) ? "#0e2038" : "#de081424"
        border.width: 1
        border.color: input.activeFocus ? win.accent : "#254369"

        RowLayout {
            anchors.fill: parent
            anchors.leftMargin: 12
            anchors.rightMargin: 6
            spacing: 6

            TextField {
                id: input
                objectName: "input"
                Layout.fillWidth: true
                Layout.fillHeight: true
                placeholderText: win.isMinimal
                    ? "Ask " + win.displayName + "..."
                    : (win.displayName.replace(/\./g, "").toLowerCase() === "friday"
                       ? "Ask " + win.displayName + ", or say \"Friday\"..."
                       : "Ask " + win.displayName + ", or use your wake word...")
                color: "#e2f0ff"
                placeholderTextColor: "#617fa3"
                selectionColor: "#2563c4"
                font.family: bridge.monoFont
                font.pixelSize: win.isMinimal ? 11 : 13
                background: Item {}
                onAccepted: win.sendCommand()
                Keys.onEscapePressed: {
                    text = ""
                    focus = false
                    if (bridge.textBarMode === "hotkey") win.barShown = false
                }
            }

            Rectangle {
                Layout.preferredWidth: win.isMinimal ? 24 : 28
                Layout.preferredHeight: win.isMinimal ? 24 : 28
                radius: 7
                color: input.text.trim() !== ""
                       ? (sendMouse.containsMouse ? "#3a84f0" : "#2563c4")
                       : "#10233d"
                Text {
                    anchors.centerIn: parent
                    text: "\u21b5"
                    color: input.text.trim() !== "" ? "#ffffff" : "#4f6f96"
                    font.pixelSize: win.isMinimal ? 12 : 14
                }
                MouseArea {
                    id: sendMouse
                    anchors.fill: parent
                    hoverEnabled: true
                    cursorShape: Qt.PointingHandCursor
                    onClicked: win.sendCommand()
                }
            }
        }
    }
}
