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

    width: isReactor ? 420 : (isOrb ? 300 : (isCompact ? 420 : 410))
    height: isReactor ? 560 : (isOrb ? 390 : (isCompact ? (showBar ? 128 : 78) : 68))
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
    property bool hudHovered: hoverArea.containsMouse || input.activeFocus || minimalInput.activeFocus
                              || gearMouse.containsMouse || stopMouse.containsMouse || quitMouse.containsMouse
    property bool _manualDrag: false
    property real _dragStartX: 0
    property real _dragStartY: 0

    function toggleBar() {
        if (bridge.textBarMode === "hidden") return
        if (bridge.textBarMode === "always") {
            requestActivate()
            if (win.isMinimal) minimalInput.forceActiveFocus()
            else input.forceActiveFocus()
            return
        }
        barShown = !barShown
        if (barShown) {
            requestActivate()
            if (win.isMinimal) minimalInput.forceActiveFocus()
            else input.forceActiveFocus()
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

    // ---- Surface backdrop for Compact & Minimal styles (Dynamic Island glass) --------------------
    Rectangle {
        visible: win.isCompact || win.isMinimal
        anchors.fill: parent
        anchors.margins: 4
        radius: win.isMinimal ? Math.round(height / 2) : 16
        color: "#ed071323"
        border.width: 1
        border.color: Qt.rgba(win.accent.r, win.accent.g, win.accent.b, win.isMinimal ? 0.55 : 0.45)

        // Subtle luminous top sheen for glass depth.
        Rectangle {
            anchors.top: parent.top
            anchors.left: parent.left
            anchors.right: parent.right
            anchors.topMargin: 1
            anchors.leftMargin: win.isMinimal ? 26 : 18
            anchors.rightMargin: win.isMinimal ? 26 : 18
            height: 1
            color: Qt.rgba(win.accent.r, win.accent.g, win.accent.b, 0.35)
        }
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

    // ---- Style 3: Compact Bar (clean two-row card, zero clipping) ---------------------------------
    RowLayout {
        id: compactHeader
        visible: win.isCompact
        anchors.top: parent.top
        anchors.left: parent.left
        anchors.right: quickActions.left
        anchors.topMargin: 14
        anchors.leftMargin: 16
        anchors.rightMargin: 10
        height: 44
        spacing: 12

        // Mini glowing core orb
        Rectangle {
            Layout.preferredWidth: 32
            Layout.preferredHeight: 32
            Layout.alignment: Qt.AlignVCenter
            radius: 16
            color: Qt.rgba(win.accent.r, win.accent.g, win.accent.b, 0.16)
            border.width: 1.5
            border.color: win.accent
            Rectangle {
                anchors.centerIn: parent
                width: 12 + bridge.level * 10
                height: width
                radius: width / 2
                color: win.accent
                Behavior on width { NumberAnimation { duration: 80 } }
                SequentialAnimation on opacity {
                    running: win.isCompact && bridge.state !== "idle"
                    loops: Animation.Infinite
                    NumberAnimation { to: 0.4; duration: 420 }
                    NumberAnimation { to: 1.0; duration: 420 }
                }
            }
        }

        ColumnLayout {
            Layout.fillWidth: true
            Layout.alignment: Qt.AlignVCenter
            spacing: 2
            RowLayout {
                Layout.fillWidth: true
                spacing: 8
                Text {
                    visible: win.statusPillText !== ""
                    text: win.statusPillText
                    color: win.accent
                    font.family: bridge.monoFont
                    font.pixelSize: 11
                    font.weight: Font.DemiBold
                    font.letterSpacing: 1.3
                    elide: Text.ElideRight
                }
                Text {
                    visible: bridge.showUsage && bridge.usageSummary !== ""
                    Layout.fillWidth: true
                    text: bridge.usageSummary
                    color: "#5f8dc2"
                    font.family: bridge.monoFont
                    font.pixelSize: 9
                    elide: Text.ElideRight
                    horizontalAlignment: Text.AlignRight
                }
            }
            Text {
                visible: bridge.showTranscript && bridge.transcript !== ""
                Layout.fillWidth: true
                text: bridge.transcript
                color: "#e2f0ff"
                font.family: bridge.monoFont
                font.pixelSize: 11
                elide: Text.ElideRight
                maximumLineCount: 1
            }
        }
    }

    // ---- Style 4: Minimal Pill (true single-line Dynamic Island) ----------------------------------
    RowLayout {
        id: minimalRow
        visible: win.isMinimal
        anchors.fill: parent
        anchors.topMargin: 8
        anchors.bottomMargin: 8
        anchors.leftMargin: 18
        anchors.rightMargin: 14
        spacing: 10

        // Live 3-bar mini equalizer indicator
        Row {
            Layout.alignment: Qt.AlignVCenter
            spacing: 3
            Repeater {
                model: 3
                Rectangle {
                    property real baseH: index === 1 ? 16 : 9
                    property real pulse: 1.0
                    anchors.verticalCenter: parent.verticalCenter
                    width: 3
                    height: Math.max(5, Math.min(22, baseH * pulse + bridge.level * (index === 1 ? 12 : 8)))
                    radius: 2
                    color: win.accent
                    SequentialAnimation on pulse {
                        running: win.isMinimal && bridge.state !== "idle"
                        loops: Animation.Infinite
                        NumberAnimation { to: 0.45; duration: 300 + index * 110; easing.type: Easing.InOutSine }
                        NumberAnimation { to: 1.18; duration: 300 + index * 110; easing.type: Easing.InOutSine }
                    }
                }
            }
        }

        TextField {
            id: minimalInput
            visible: win.showBar
            Layout.fillWidth: true
            Layout.fillHeight: true
            placeholderText: win.statusPillText !== "" ? win.statusPillText + "  \u2014  Ask..." : "Ask " + win.displayName + "..."
            color: "#e2f0ff"
            placeholderTextColor: "#7597bf"
            selectionColor: "#2563c4"
            font.family: bridge.monoFont
            font.pixelSize: 12
            verticalAlignment: Text.AlignVCenter
            background: Item {}
            onAccepted: {
                if (text.trim() !== "") {
                    bridge.submit(text)
                    text = ""
                    if (bridge.textBarMode === "hotkey") win.barShown = false
                }
            }
            Keys.onEscapePressed: {
                text = ""
                focus = false
                if (bridge.textBarMode === "hotkey") win.barShown = false
            }
        }
        Text {
            visible: !win.showBar
            Layout.fillWidth: true
            Layout.alignment: Qt.AlignVCenter
            text: (bridge.showTranscript && bridge.transcript !== "") ? bridge.transcript : (win.statusPillText || win.displayName)
            color: (bridge.showTranscript && bridge.transcript !== "") ? "#e2f0ff" : win.accent
            font.family: bridge.monoFont
            font.pixelSize: 12
            elide: Text.ElideRight
        }

        Rectangle {
            visible: win.showBar && minimalInput.text.trim() !== ""
            Layout.preferredWidth: 28; Layout.preferredHeight: 28; radius: 14
            Layout.alignment: Qt.AlignVCenter
            color: minSendMouse.containsMouse ? "#3a84f0" : "#2563c4"
            Text { anchors.centerIn: parent; text: "\u21b5"; color: "#ffffff"; font.pixelSize: 13 }
            MouseArea {
                id: minSendMouse; anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor
                onClicked: {
                    if (minimalInput.text.trim() !== "") {
                        bridge.submit(minimalInput.text)
                        minimalInput.text = ""
                        if (bridge.textBarMode === "hotkey") win.barShown = false
                    }
                }
            }
        }
        Rectangle {
            visible: bridge.state !== "idle"
            Layout.preferredWidth: 42; Layout.preferredHeight: 24; radius: 12
            Layout.alignment: Qt.AlignVCenter
            color: minStopMouse.containsMouse ? "#aa8c2430" : "#1c1220"
            border.width: 1; border.color: "#ff6b6b"
            Text { anchors.centerIn: parent; text: "STOP"; color: "#ffb8b8"; font.pixelSize: 9; font.weight: Font.Bold }
            MouseArea { id: minStopMouse; anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor; onClicked: bridge.stop() }
        }
        Rectangle {
            Layout.preferredWidth: 26; Layout.preferredHeight: 26; radius: 13
            Layout.alignment: Qt.AlignVCenter
            color: minGearMouse.containsMouse ? "#18345c" : "transparent"
            Text { anchors.centerIn: parent; text: "\u2699"; color: "#9bc0e8"; font.pixelSize: 13 }
            MouseArea { id: minGearMouse; anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor; onClicked: settings.open() }
        }
        Rectangle {
            Layout.preferredWidth: 24; Layout.preferredHeight: 24; radius: 12
            Layout.alignment: Qt.AlignVCenter
            color: minQuitMouse.containsMouse ? "#8c2430" : "transparent"
            Text { anchors.centerIn: parent; text: "\u00d7"; color: minQuitMouse.containsMouse ? "#ffffff" : "#7597bf"; font.pixelSize: 14 }
            MouseArea { id: minQuitMouse; anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor; onClicked: bridge.quit() }
        }
    }

    // ---- Floating quick-action pills (Reactor, Orb & Compact) -------------------------------------
    Row {
        id: quickActions
        visible: !win.isMinimal
        anchors.top: parent.top
        anchors.right: parent.right
        anchors.topMargin: win.isCompact ? 24 : 12
        anchors.rightMargin: win.isCompact ? 14 : 20
        spacing: 6
        opacity: (win.hudHovered || bridge.state !== "idle" || win.isCompact) ? 0.95 : 0.0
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

    // (Compact usage readout is shown inline inside compactHeader now.)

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

    // ---- Command Bar (Reactor, Orb & Compact; Minimal uses inline input) --------------------------
    Rectangle {
        id: inputWrap
        visible: win.showBar && !win.isMinimal
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.bottom: parent.bottom
        anchors.margins: win.isCompact ? 14 : 18
        anchors.topMargin: 0
        height: win.isCompact ? 40 : 44
        radius: win.isCompact ? 12 : 11
        color: win.isCompact ? "#0d2038" : "#de081424"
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
