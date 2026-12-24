import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import QtQuick.Window

ApplicationWindow {
    id: root
    title: "Friday Settings"
    width: 820
    height: 680
    minimumWidth: 720
    minimumHeight: 560
    visible: false
    // Standalone frameless top-level window so Windows never locks dragging to the parent Tool HUD.
    flags: Qt.Window | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint
    transientParent: null
    color: "transparent"

    property bool _positioned: false
    property bool _manualDrag: false
    property real _dragStartX: 0
    property real _dragStartY: 0

    palette.window: "#081424"
    palette.windowText: "#e2f0ff"
    palette.base: "#0e2038"
    palette.text: "#e2f0ff"
    palette.button: "#163056"
    palette.buttonText: "#e2f0ff"
    palette.highlight: "#2563c4"
    palette.highlightedText: "#ffffff"
    palette.placeholderText: "#617fa3"

    property var info: ({ providers: {}, provider_names: [], voices: [], stt_models: [],
                          stt_languages: [], text_bar_modes: [], mcp_servers: [] })
    property var mcpList: []      // servers being edited: [{name, target, enabled, confirm}]
    property var mcpLive: ({})    // name -> {status, error, tools}, refreshed while the MCP tab is open
    property int currentTab: 0
    property bool dirty: false
    property bool loading: false
    property bool loadingPersonality: false

    readonly property var engines: ["auto", "duckduckgo", "brave", "startpage", "yahoo", "mojeek", "wikipedia"]
    readonly property var barLabels: ({ always: "Always visible", hotkey: "Show with a shortcut", hidden: "Hidden (voice only)" })
    readonly property var hudStyleLabels: ({
        reactor: "Arc Reactor (full animated HUD)",
        orb: "Glowing Orb (clean, minimal rings)",
        compact: "Compact Bar (horizontal corner widget)",
        minimal: "Minimal Pill (ultra-light, battery friendly)"
    })
    readonly property var navItems: [
        { label: "Models",      desc: "Provider, fast/strong routing, vision & token controls" },
        { label: "Control",     desc: "Shell safety, mouse/keyboard, accessibility & search" },
        { label: "Voice",       desc: "TTS engine, voice selection, speed & speakers" },
        { label: "Listening",   desc: "Microphone, barge-in, speech recognition & wake words" },
        { label: "Interface",   desc: "Text bar, global shortcuts, startup & context" },
        { label: "Personality", desc: "Tone, humour, reply length & greeting preview" },
        { label: "Prompt",      desc: "Operational system prompt & safety behavior" },
        { label: "MCP Servers", desc: "External tool servers over stdio or Streamable HTTP" }
    ]

    function open() {
        reload()
        if (!_positioned && root.screen) {
            x = root.screen.virtualX + Math.round((root.screen.desktopAvailableWidth - width) / 2)
            y = root.screen.virtualY + Math.round((root.screen.desktopAvailableHeight - height) / 2)
            _positioned = true
        }
        show()
        raise()
        requestActivate()
    }

    function beginWindowDrag(mx, my) {
        if (root.startSystemMove()) {
            _manualDrag = false
        } else {
            _manualDrag = true
            _dragStartX = mx
            _dragStartY = my
        }
    }

    function updateWindowDrag(mx, my) {
        if (_manualDrag) {
            root.x += mx - _dragStartX
            root.y += my - _dragStartY
        }
    }

    function markDirty() {
        if (!loading) dirty = true
    }

    // "System default" first, then the devices. A saved device that is unplugged stays selectable.
    function deviceModel(names, saved) {
        var list = ["System default"].concat(names)
        if (saved !== "" && list.indexOf(saved) < 0) list.push(saved)
        return list
    }
    function deviceValue(box) { return box.currentIndex <= 0 ? "" : box.model[box.currentIndex] }

    function keyIndex(items, key) {
        if (!items) return 0
        for (var i = 0; i < items.length; i++) if (items[i].key === key) return i
        return 0
    }

    function applyPreset(index) {
        if (!info.personality_presets) return
        var p = info.personality_presets[index]
        if (!p) return
        if (p.key !== "custom") {   // custom keeps whatever text is there, as a starting point
            loadingPersonality = true
            behaviourArea.text = p.description
            loadingPersonality = false
        }
        humourBox.currentIndex = keyIndex(info.humour_levels, p.humour)
        lengthBox.currentIndex = keyIndex(info.reply_lengths, p.length)
        updateGreeting()
        markDirty()
    }

    // Typing your own description switches the preset to Custom.
    function behaviourEdited() {
        if (loadingPersonality || loading || !info.personality_presets) return
        var p = info.personality_presets[presetBox.currentIndex]
        if (p && p.key !== "custom" && behaviourArea.text !== p.description)
            presetBox.currentIndex = keyIndex(info.personality_presets, "custom")
        markDirty()
    }

    function updateGreeting() {
        if (!info.personality_presets) return
        var p = info.personality_presets[presetBox.currentIndex]
        greetingPreview.text = "\u201c" + bridge.previewGreeting(p ? p.key : "friday", addressField.text) + "\u201d"
    }

    function refreshMcp(servers) {
        var live = {}
        for (var i = 0; i < servers.length; i++) live[servers[i].name] = servers[i]
        mcpLive = live
    }

    function currentProviderInfo() {
        return (info.providers && info.providers[providerBox.currentText]) || null
    }

    function hasFastRoutingActive() {
        var f = (fastModelBox.editText || "").trim()
        var m = (modelBox.editText || "").trim()
        return modelRoutingSwitch.checked && f !== "" && f !== m
    }

    Timer {
        interval: 1500
        repeat: true
        running: root.visible && root.currentTab === 7
        onTriggered: root.refreshMcp(bridge.mcpStatus())
    }

    function indexOr0(list, value) {
        if (!list) return 0
        var i = list.indexOf(value)
        return i < 0 ? 0 : i
    }

    function reload() {
        loading = true
        info = bridge.settingsState()
        providerBox.model = info.provider_names
        providerBox.currentIndex = indexOr0(info.provider_names, info.provider)
        fill(providerBox.currentText)
        roundsBox.value = info.max_tool_rounds
        modelRoutingSwitch.checked = info.model_routing
        toolRoutingSwitch.checked = info.tool_routing
        topKBox.value = info.tool_top_k
        tokenCapBox.value = info.max_turn_tokens || 0
        shellBox.currentIndex = Math.max(0, ["risky", "changes", "always"].indexOf(info.shell_confirm))
        computerSwitch.checked = info.computer_enabled
        computerBox.currentIndex = info.computer_confirm === "always" ? 1 : 0
        a11ySwitch.checked = info.prefer_accessibility
        searchBox.currentIndex = Math.max(0, engines.indexOf(info.search_engine))

        sttBox.model = info.stt_models
        sttBox.currentIndex = indexOr0(info.stt_models, info.stt_model)
        langBox.model = info.stt_languages
        langBox.currentIndex = indexOr0(info.stt_languages, info.stt_language)
        voiceBox.model = info.voices
        voiceBox.currentIndex = info.voices.indexOf(info.tts_voice)
        if (voiceBox.currentIndex < 0) voiceBox.editText = info.tts_voice
        wakeField.text = info.wake_words.join(", ")
        speakSwitch.checked = info.speak_replies
        speedSlider.value = info.tts_speed
        engineBox.currentIndex = info.tts_engine === "kokoro" ? 1 : 0
        kokoroBox.model = info.kokoro_voices
        kokoroBox.currentIndex = indexOr0(info.kokoro_voices, info.kokoro_voice)
        presetBox.model = info.personality_presets
        presetBox.currentIndex = keyIndex(info.personality_presets, info.personality_preset)
        loadingPersonality = true
        behaviourArea.text = info.personality_description
        loadingPersonality = false
        humourBox.model = info.humour_levels
        humourBox.currentIndex = keyIndex(info.humour_levels, info.personality_humour)
        lengthBox.model = info.reply_lengths
        lengthBox.currentIndex = keyIndex(info.reply_lengths, info.personality_length)
        addressField.text = info.address_as
        updateGreeting()
        inBox.model = deviceModel(info.input_devices, info.input_device)
        inBox.currentIndex = info.input_device === "" ? 0 : inBox.model.indexOf(info.input_device)
        outBox.model = deviceModel(info.output_devices, info.output_device)
        outBox.currentIndex = info.output_device === "" ? 0 : outBox.model.indexOf(info.output_device)
        autostartSwitch.checked = info.autostart
        updateSwitch.checked = info.update_check
        windowSwitch.checked = info.active_window
        mcpList = info.mcp_servers.map(function (m) {
            return { name: m.name, target: m.target, enabled: m.enabled, confirm: m.confirm }
        })
        refreshMcp(info.mcp_servers)
        bargeSwitch.checked = info.barge_in

        barBox.model = info.text_bar_modes.map(function (m) { return barLabels[m] })
        barBox.currentIndex = indexOr0(info.text_bar_modes, info.text_bar)
        hudStyleBox.currentIndex = indexOr0(info.hud_styles || ["reactor"], info.hud_style || "reactor")
        assistantNameField.text = info.assistant_name || "F.R.I.D.A.Y"
        showNameSwitch.checked = info.show_name !== false
        showStateSwitch.checked = info.show_state !== false
        showUsageSwitch.checked = info.show_usage !== false
        showTranscriptSwitch.checked = info.show_transcript !== false
        barKeyField.text = info.text_bar_hotkey
        stopKeyField.text = info.stop_hotkey

        promptArea.text = info.system_prompt
        status.text = ""
        dirty = false
        loading = false
    }

    function saveNow() {
        var values = {
            provider: providerBox.currentText,
            model: modelBox.editText,
            fast_model: fastModelBox.editText,
            vision_model: visionBox.editText,
            api_key: keyField.text,
            max_tool_rounds: roundsBox.value,
            tool_routing: toolRoutingSwitch.checked,
            tool_top_k: topKBox.value,
            model_routing: modelRoutingSwitch.checked,
            max_turn_tokens: tokenCapBox.value,
            shell_confirm: ["risky", "changes", "always"][shellBox.currentIndex],
            computer_enabled: computerSwitch.checked,
            computer_confirm: computerBox.currentIndex === 1 ? "always" : "risky",
            prefer_accessibility: a11ySwitch.checked,
            search_engine: engines[searchBox.currentIndex],
            stt_model: sttBox.currentText,
            stt_language: langBox.currentText,
            tts_voice: voiceBox.editText,
            wake_words: wakeField.text,
            speak_replies: speakSwitch.checked,
            tts_speed: speedSlider.value,
            tts_engine: engineBox.currentIndex === 1 ? "kokoro" : "piper",
            kokoro_voice: kokoroBox.currentText,
            address_as: addressField.text,
            personality_preset: info.personality_presets[presetBox.currentIndex].key,
            personality_description: behaviourArea.text,
            personality_humour: info.humour_levels[humourBox.currentIndex].key,
            personality_length: info.reply_lengths[lengthBox.currentIndex].key,
            input_device: deviceValue(inBox),
            output_device: deviceValue(outBox),
            autostart: autostartSwitch.checked,
            update_check: updateSwitch.checked,
            active_window: windowSwitch.checked,
            mcp_servers: mcpList,
            barge_in: bargeSwitch.checked,
            text_bar: info.text_bar_modes[barBox.currentIndex],
            hud_style: (info.hud_styles || ["reactor"])[hudStyleBox.currentIndex],
            assistant_name: assistantNameField.text,
            show_name: showNameSwitch.checked,
            show_state: showStateSwitch.checked,
            show_usage: showUsageSwitch.checked,
            show_transcript: showTranscriptSwitch.checked,
            text_bar_hotkey: barKeyField.text,
            stop_hotkey: stopKeyField.text,
            system_prompt: promptArea.text
        }
        var r = bridge.saveSettings(values)
        status.color = r.ok ? "#6ee7a0" : "#ff8a8a"
        status.text = r.message
        if (r.ok) {
            var keepMessage = r.message
            reload()
            status.color = "#6ee7a0"
            status.text = keepMessage
        }
    }

    // Show the saved values for one provider.
    function fill(name) {
        var p = info.providers[name]
        if (!p) return
        setChoices(modelBox, [], p.model)
        setChoices(fastModelBox, [], p.fast_model || "")
        setChoices(visionBox, [], p.vision_model)
        modelStatus.text = ""
        keyField.text = ""
        keyLabel.text = p.api_key_env !== "" ? "API key (" + p.api_key_env + ")" : "API key"
        keyField.enabled = p.api_key_env !== ""
        keyField.placeholderText = p.api_key_env === "" ? "Not needed for this provider"
            : (p.has_key ? "Saved — leave blank to keep" : "Paste your API key")
        if (p.api_key_env === "" || p.has_key) loadModels(false)
    }

    // An editable combo box: offer `choices`, keep `value` (which may not be in the list) as the text.
    function setChoices(box, choices, value) {
        var list = choices.slice()
        if (value !== "" && list.indexOf(value) < 0) list.unshift(value)
        box.model = list
        box.currentIndex = list.indexOf(value)
        box.editText = value
    }

    function loadModels(force) {
        modelStatus.color = "#6d8fb5"
        modelStatus.text = "Loading models from " + providerBox.currentText + "..."
        bridge.fetchModels(providerBox.currentText, keyField.text, force === true)
    }

    Connections {
        target: bridge
        function onModelsFetched(provider, models, visionModels, error) {
            if (provider !== providerBox.currentText) return
            if (error !== "") {
                modelStatus.color = "#ff8a8a"
                modelStatus.text = "Couldn't load models: " + error + " You can still type a model name."
                return
            }
            var prevLoading = loading
            loading = true
            var model = modelBox.editText, fast = fastModelBox.editText, vision = visionBox.editText
            setChoices(modelBox, models, model)
            setChoices(fastModelBox, [""].concat(models), fast)
            setChoices(visionBox, [""].concat(visionModels), vision)
            loading = prevLoading
            if (models.length > 0 && model !== "" && models.indexOf(model) < 0) {
                modelStatus.color = "#ffb85c"
                modelStatus.text = "\u201c" + model + "\u201d isn't in " + provider + "'s list for your key anymore. Pick one of the " + models.length + " models offered."
                return
            }
            modelStatus.color = "#6ee7a0"
            modelStatus.text = models.length + " tool-capable models loaded."
        }
    }

    Shortcut { sequences: [StandardKey.Save]; onActivated: root.saveNow() }
    Shortcut { sequence: "Esc"; onActivated: root.close() }

    // ---- Reusable themed components -----------------------------------------------------------------
    component SectionCard: Rectangle {
        id: card
        property string title: ""
        default property alias content: cardCol.data
        Layout.fillWidth: true
        implicitHeight: cardCol.implicitHeight + 28
        radius: 10
        color: "#0c1c33"
        border.width: 1
        border.color: "#1b3454"

        ColumnLayout {
            id: cardCol
            anchors.fill: parent
            anchors.margins: 14
            spacing: 6

            Label {
                visible: card.title !== ""
                text: card.title.toUpperCase()
                color: "#6da8eb"
                font.pixelSize: 10
                font.weight: Font.DemiBold
                font.letterSpacing: 1.4
                Layout.bottomMargin: 2
            }
        }
    }

    component Pill: Rectangle {
        property string text: ""
        property color tone: "#6d8fb5"
        implicitWidth: pillLbl.implicitWidth + 16
        implicitHeight: 22
        radius: 11
        color: Qt.rgba(tone.r, tone.g, tone.b, 0.14)
        border.width: 1
        border.color: Qt.rgba(tone.r, tone.g, tone.b, 0.42)
        Label {
            id: pillLbl
            anchors.centerIn: parent
            text: parent.text
            color: parent.tone
            font.pixelSize: 11
            font.weight: Font.Medium
        }
    }

    component FieldLabel: Label {
        color: "#9bc0e8"
        font.pixelSize: 12
        font.weight: Font.Medium
        Layout.topMargin: 4
    }

    component Hint: Label {
        color: "#6282a6"
        font.pixelSize: 11
        wrapMode: Text.WordWrap
        Layout.fillWidth: true
        lineHeight: 1.2
    }

    component Field: TextField {
        Layout.fillWidth: true
        implicitHeight: 34
        leftPadding: 10
        rightPadding: 10
        color: "#e2f0ff"
        selectionColor: "#2563c4"
        placeholderTextColor: "#5b799c"
        font.family: bridge.monoFont
        font.pixelSize: 12
        onTextEdited: root.markDirty()
        background: Rectangle {
            radius: 7
            color: parent.enabled ? "#0e223d" : "#0a182c"
            border.width: 1
            border.color: parent.activeFocus ? "#4c9aff" : "#223f63"
        }
    }

    component StyledCombo: ComboBox {
        id: cb
        Layout.fillWidth: true
        implicitHeight: 34
        leftPadding: 10
        rightPadding: 28
        font.pixelSize: 12
        onActivated: root.markDirty()
        onEditTextChanged: if (editable && activeFocus) root.markDirty()

        contentItem: Item {
            Text {
                anchors.fill: parent
                visible: !cb.editable
                text: cb.displayText
                font: cb.font
                color: cb.enabled ? "#e2f0ff" : "#5e7a99"
                verticalAlignment: Text.AlignVCenter
                elide: Text.ElideRight
            }
            TextInput {
                anchors.fill: parent
                visible: cb.editable
                text: cb.editText
                font: cb.font
                color: cb.enabled ? "#e2f0ff" : "#5e7a99"
                selectionColor: "#2563c4"
                verticalAlignment: Text.AlignVCenter
                clip: true
                onTextEdited: { cb.editText = text; root.markDirty() }
            }
        }
        background: Rectangle {
            radius: 7
            color: cb.enabled ? "#0e223d" : "#0a182c"
            border.width: 1
            border.color: cb.activeFocus || cb.popup.visible ? "#4c9aff" : "#223f63"
        }
        indicator: Canvas {
            x: cb.width - width - 10
            y: (cb.height - height) / 2
            width: 10
            height: 6
            onPaint: {
                var ctx = getContext("2d")
                ctx.reset()
                ctx.moveTo(0, 0); ctx.lineTo(width / 2, height); ctx.lineTo(width, 0)
                ctx.strokeStyle = cb.enabled ? "#7ea8d9" : "#4b6482"
                ctx.lineWidth = 1.6
                ctx.stroke()
            }
        }
        delegate: ItemDelegate {
            required property var modelData
            required property int index
            width: cb.width
            implicitHeight: 32
            highlighted: cb.highlightedIndex === index
            contentItem: Text {
                text: cb.textRole && modelData && typeof modelData === "object" ? modelData[cb.textRole] : String(modelData)
                color: highlighted ? "#ffffff" : "#d8ecff"
                font.pixelSize: 12
                elide: Text.ElideRight
                verticalAlignment: Text.AlignVCenter
            }
            background: Rectangle {
                radius: 5
                color: highlighted ? "#2155a8" : "transparent"
            }
        }
        popup: Popup {
            y: cb.height + 3
            width: cb.width
            implicitHeight: Math.min(contentItem.implicitHeight + 8, 260)
            padding: 4
            background: Rectangle {
                radius: 8
                color: "#0b1c33"
                border.width: 1
                border.color: "#2b4d78"
            }
            contentItem: ListView {
                clip: true
                implicitHeight: contentHeight
                model: cb.popup.visible ? cb.delegateModel : null
                currentIndex: cb.highlightedIndex
                ScrollIndicator.vertical: ScrollIndicator {}
            }
        }
    }

    component StyledSwitch: Switch {
        id: sw
        Layout.fillWidth: true
        implicitHeight: 30
        spacing: 10
        onToggled: root.markDirty()
        indicator: Rectangle {
            implicitWidth: 38
            implicitHeight: 20
            x: sw.leftPadding
            y: (sw.height - height) / 2
            radius: 10
            color: sw.checked ? "#2b72db" : "#1a304d"
            border.width: 1
            border.color: sw.checked ? "#4c9aff" : "#2d4c73"
            opacity: sw.enabled ? 1.0 : 0.45
            Behavior on color { ColorAnimation { duration: 120 } }

            Rectangle {
                x: sw.checked ? parent.width - width - 3 : 3
                y: 3
                width: 14
                height: 14
                radius: 7
                color: sw.checked ? "#ffffff" : "#8fb0d4"
                Behavior on x { NumberAnimation { duration: 120; easing.type: Easing.OutQuad } }
            }
        }
        contentItem: Text {
            text: sw.text
            color: sw.enabled ? "#d8ecff" : "#5e7a99"
            font.pixelSize: 12
            verticalAlignment: Text.AlignVCenter
            leftPadding: sw.indicator.width + sw.spacing
            wrapMode: Text.WordWrap
        }
    }

    component StyledSpin: SpinBox {
        id: sb
        editable: true
        implicitHeight: 34
        implicitWidth: 112
        onValueModified: root.markDirty()
        contentItem: TextInput {
            text: sb.textFromValue(sb.value, sb.locale)
            font.pixelSize: 12
            font.family: bridge.monoFont
            color: sb.enabled ? "#e2f0ff" : "#5e7a99"
            selectionColor: "#2563c4"
            horizontalAlignment: Qt.AlignHCenter
            verticalAlignment: Qt.AlignVCenter
            validator: sb.validator
            onTextEdited: root.markDirty()
        }
        background: Rectangle {
            radius: 7
            color: sb.enabled ? "#0e223d" : "#0a182c"
            border.width: 1
            border.color: sb.activeFocus ? "#4c9aff" : "#223f63"
        }
        up.indicator: Rectangle {
            x: sb.width - width
            height: sb.height
            width: 28
            radius: 7
            color: sb.up.pressed ? "#2155a8" : sb.up.hovered ? "#17365e" : "transparent"
            Text { anchors.centerIn: parent; text: "+"; color: sb.enabled ? "#9ec4f0" : "#4b6482"; font.pixelSize: 14 }
        }
        down.indicator: Rectangle {
            x: 0
            height: sb.height
            width: 28
            radius: 7
            color: sb.down.pressed ? "#2155a8" : sb.down.hovered ? "#17365e" : "transparent"
            Text { anchors.centerIn: parent; text: "\u2212"; color: sb.enabled ? "#9ec4f0" : "#4b6482"; font.pixelSize: 14 }
        }
    }

    component ActionButton: Button {
        id: btn
        property bool primary: false
        implicitHeight: 34
        leftPadding: 14
        rightPadding: 14
        contentItem: Text {
            text: btn.text
            color: btn.primary ? "#ffffff" : (btn.enabled ? "#cfe4ff" : "#5b799c")
            font.pixelSize: 12
            font.weight: btn.primary ? Font.DemiBold : Font.Normal
            horizontalAlignment: Text.AlignHCenter
            verticalAlignment: Text.AlignVCenter
        }
        background: Rectangle {
            radius: 7
            color: btn.primary
                   ? (btn.down ? "#1f59b0" : btn.hovered ? "#3a84f0" : "#2b72db")
                   : (btn.down ? "#143054" : btn.hovered ? "#193a66" : "#102542")
            border.width: btn.primary ? 0 : 1
            border.color: btn.hovered ? "#3a6ca8" : "#223f63"
            opacity: btn.enabled ? 1.0 : 0.5
        }
    }

    // ---- Main layout: Bordered frameless shell (Sidebar + Content) ---------------------------------
    Rectangle {
        anchors.fill: parent
        radius: 12
        color: "#081424"
        border.width: 1
        border.color: "#213f66"
        clip: true

        RowLayout {
            anchors.fill: parent
            anchors.margins: 1
            spacing: 0

            // Sidebar
            Rectangle {
                id: sidebar
                Layout.fillHeight: true
                Layout.preferredWidth: 176
                color: "#06101e"

                // Dragging the empty top header area moves the window too.
                MouseArea {
                    anchors.top: parent.top
                    anchors.left: parent.left
                    anchors.right: parent.right
                    height: 64
                    acceptedButtons: Qt.LeftButton
                    onPressed: function (mouse) { root.beginWindowDrag(mouse.x, mouse.y) }
                    onPositionChanged: function (mouse) { if (pressed) root.updateWindowDrag(mouse.x, mouse.y) }
                    onReleased: root._manualDrag = false
                }

            Rectangle {
                anchors.top: parent.top
                anchors.bottom: parent.bottom
                anchors.right: parent.right
                width: 1
                color: "#162d4a"
            }

            ColumnLayout {
                anchors.fill: parent
                anchors.margins: 12
                spacing: 4

                Label {
                    text: "FRIDAY"
                    color: "#e2f0ff"
                    font.pixelSize: 16
                    font.weight: Font.Bold
                    font.letterSpacing: 3
                    Layout.leftMargin: 8
                    Layout.topMargin: 6
                }
                Label {
                    text: "Settings"
                    color: "#5f82ab"
                    font.pixelSize: 11
                    Layout.leftMargin: 8
                    Layout.bottomMargin: 10
                }

                // Keep objectName "tabs" for compatibility.
                ColumnLayout {
                    id: tabs
                    objectName: "tabs"
                    property alias currentIndex: root.currentTab
                    Layout.fillWidth: true
                    spacing: 2

                    Repeater {
                        model: root.navItems
                        delegate: Rectangle {
                            required property var modelData
                            required property int index
                            readonly property bool active: root.currentTab === index
                            Layout.fillWidth: true
                            implicitHeight: 36
                            radius: 7
                            color: active ? "#112847" : (navMouse.containsMouse ? "#0b1d36" : "transparent")

                            Rectangle {
                                visible: parent.active
                                width: 3
                                height: 18
                                radius: 2
                                anchors.left: parent.left
                                anchors.verticalCenter: parent.verticalCenter
                                color: "#4c9aff"
                            }

                            RowLayout {
                                anchors.fill: parent
                                anchors.leftMargin: 14
                                anchors.rightMargin: 10
                                Label {
                                    text: modelData.label
                                    color: parent.parent.active ? "#ffffff" : "#8eb2db"
                                    font.pixelSize: 12
                                    font.weight: parent.parent.active ? Font.DemiBold : Font.Normal
                                    Layout.fillWidth: true
                                }
                                Rectangle {
                                    visible: index === 7 && root.mcpList.length > 0
                                    width: 18
                                    height: 16
                                    radius: 8
                                    color: "#1b3a63"
                                    Label {
                                        anchors.centerIn: parent
                                        text: root.mcpList.length
                                        color: "#9bc4f5"
                                        font.pixelSize: 10
                                    }
                                }
                            }

                            MouseArea {
                                id: navMouse
                                anchors.fill: parent
                                hoverEnabled: true
                                cursorShape: Qt.PointingHandCursor
                                onClicked: root.currentTab = index
                            }
                        }
                    }
                }

                Item { Layout.fillHeight: true }

                Rectangle {
                    Layout.fillWidth: true
                    implicitHeight: activeSummary.implicitHeight + 16
                    radius: 8
                    color: "#0b1b30"
                    border.width: 1
                    border.color: "#19314f"
                    ColumnLayout {
                        id: activeSummary
                        anchors.fill: parent
                        anchors.margins: 8
                        spacing: 2
                        Label {
                            text: (providerBox.currentText || "provider").toUpperCase()
                            color: "#6da8eb"
                            font.pixelSize: 9
                            font.weight: Font.DemiBold
                            font.letterSpacing: 1
                        }
                        Label {
                            Layout.fillWidth: true
                            text: modelBox.editText || "No model"
                            color: "#cfe4ff"
                            font.family: bridge.monoFont
                            font.pixelSize: 10
                            elide: Text.ElideRight
                        }
                    }
                }
            }
        }

        // Content + sticky footer
        ColumnLayout {
            Layout.fillWidth: true
            Layout.fillHeight: true
            spacing: 0

            // Page header (also serves as the window drag bar)
            Item {
                Layout.fillWidth: true
                implicitHeight: headerCol.implicitHeight + 22

                MouseArea {
                    anchors.fill: parent
                    acceptedButtons: Qt.LeftButton
                    onPressed: function (mouse) { root.beginWindowDrag(mouse.x, mouse.y) }
                    onPositionChanged: function (mouse) { if (pressed) root.updateWindowDrag(mouse.x, mouse.y) }
                    onReleased: root._manualDrag = false
                }

                ColumnLayout {
                    id: headerCol
                    anchors.left: parent.left
                    anchors.right: winButtons.left
                    anchors.verticalCenter: parent.verticalCenter
                    anchors.leftMargin: 22
                    anchors.rightMargin: 10
                    spacing: 2
                    RowLayout {
                        Layout.fillWidth: true
                        Label {
                            text: root.navItems[root.currentTab].label
                            color: "#e2f0ff"
                            font.pixelSize: 19
                            font.weight: Font.DemiBold
                            Layout.fillWidth: true
                        }
                        Pill {
                            visible: root.dirty
                            text: "Unsaved changes"
                            tone: "#ffb85c"
                        }
                    }
                    Label {
                        text: root.navItems[root.currentTab].desc
                        color: "#6282a6"
                        font.pixelSize: 12
                        elide: Text.ElideRight
                        Layout.fillWidth: true
                    }
                }

                // Window controls (Minimize / Close)
                RowLayout {
                    id: winButtons
                    anchors.top: parent.top
                    anchors.right: parent.right
                    anchors.topMargin: 10
                    anchors.rightMargin: 12
                    spacing: 4

                    Rectangle {
                        width: 28; height: 26; radius: 6
                        color: minMouse.containsMouse ? "#163056" : "transparent"
                        Text { anchors.centerIn: parent; text: "\u2212"; color: "#8fb4dd"; font.pixelSize: 14 }
                        MouseArea {
                            id: minMouse; anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor
                            onClicked: root.showMinimized()
                        }
                    }
                    Rectangle {
                        width: 28; height: 26; radius: 6
                        color: closeMouse.containsMouse ? "#a8323e" : "transparent"
                        Text { anchors.centerIn: parent; text: "\u00d7"; color: closeMouse.containsMouse ? "#ffffff" : "#8fb4dd"; font.pixelSize: 16 }
                        MouseArea {
                            id: closeMouse; anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor
                            onClicked: root.close()
                        }
                    }
                }
            }

            Rectangle { Layout.fillWidth: true; height: 1; color: "#142a45" }

            // Pages
            StackLayout {
                Layout.fillWidth: true
                Layout.fillHeight: true
                Layout.leftMargin: 20
                Layout.rightMargin: 20
                Layout.topMargin: 14
                Layout.bottomMargin: 10
                currentIndex: root.currentTab

                // ---- 0: Models & Routing ----
                ScrollView {
                    id: tabScroll0
                    clip: true
                    contentWidth: availableWidth
                    ColumnLayout {
                        width: tabScroll0.availableWidth
                        spacing: 12

                        SectionCard {
                            title: "Provider & Authentication"
                            RowLayout {
                                Layout.fillWidth: true
                                spacing: 10
                                ColumnLayout {
                                    Layout.fillWidth: true
                                    spacing: 4
                                    FieldLabel { text: "Provider"; Layout.topMargin: 0 }
                                    StyledCombo {
                                        id: providerBox
                                        objectName: "providerBox"
                                        onActivated: { root.fill(currentText); root.markDirty() }
                                    }
                                }
                                ColumnLayout {
                                    Layout.fillWidth: true
                                    spacing: 4
                                    RowLayout {
                                        Layout.fillWidth: true
                                        FieldLabel { id: keyLabel; text: "API key"; Layout.topMargin: 0; Layout.fillWidth: true }
                                        Pill {
                                            readonly property var p: root.currentProviderInfo()
                                            text: !p || p.api_key_env === "" ? "No key needed"
                                                  : (keyField.text !== "" ? "New key" : (p.has_key ? "Key saved" : "Missing"))
                                            tone: !p || p.api_key_env === "" ? "#6d8fb5"
                                                  : (keyField.text !== "" || p.has_key ? "#6ee7a0" : "#ffb85c")
                                        }
                                    }
                                    Field { id: keyField; objectName: "keyField"; echoMode: TextInput.Password }
                                }
                            }
                        }

                        SectionCard {
                            title: "Models & Smart Routing"
                            RowLayout {
                                Layout.fillWidth: true
                                spacing: 8
                                FieldLabel { text: "Primary / strong model"; Layout.topMargin: 0; Layout.fillWidth: true }
                                Pill {
                                    text: root.hasFastRoutingActive() ? "Fast/Strong active" : "Single model"
                                    tone: root.hasFastRoutingActive() ? "#6ee7a0" : "#6d8fb5"
                                }
                                ActionButton {
                                    objectName: "loadModelsButton"
                                    text: "Load models"
                                    implicitHeight: 28
                                    onClicked: root.loadModels(true)
                                }
                            }
                            StyledCombo { id: modelBox; objectName: "modelBox"; editable: true }
                            Label {
                                id: modelStatus
                                objectName: "modelStatus"
                                Layout.fillWidth: true
                                wrapMode: Text.WordWrap
                                font.pixelSize: 11
                                color: "#6282a6"
                                visible: text !== ""
                            }

                            RowLayout {
                                Layout.fillWidth: true
                                spacing: 10
                                ColumnLayout {
                                    Layout.fillWidth: true
                                    spacing: 4
                                    FieldLabel { text: "Fast model (optional)" }
                                    StyledCombo {
                                        id: fastModelBox
                                        objectName: "fastModelBox"
                                        editable: true
                                        enabled: modelRoutingSwitch.checked
                                    }
                                }
                                ColumnLayout {
                                    Layout.fillWidth: true
                                    spacing: 4
                                    FieldLabel { text: "Vision model (screen fallback)" }
                                    StyledCombo { id: visionBox; objectName: "visionBox"; editable: true }
                                }
                            }

                            StyledSwitch {
                                id: modelRoutingSwitch
                                objectName: "modelRoutingSwitch"
                                text: "Route simple turns to the fast model (auto-escalates on failure or complex tasks)"
                            }
                        }

                        SectionCard {
                            title: "Token Efficiency & Budgets"
                            StyledSwitch {
                                id: toolRoutingSwitch
                                objectName: "toolRoutingSwitch"
                                text: "Only send relevant tools per request (loads others on demand)"
                            }
                            RowLayout {
                                Layout.fillWidth: true
                                spacing: 20
                                Layout.topMargin: 4
                                ColumnLayout {
                                    spacing: 4
                                    FieldLabel { text: "Max steps per request"; Layout.topMargin: 0 }
                                    StyledSpin { id: roundsBox; objectName: "roundsBox"; from: 1; to: 20 }
                                }
                                ColumnLayout {
                                    spacing: 4
                                    FieldLabel { text: "Extra routed tools"; Layout.topMargin: 0 }
                                    StyledSpin { id: topKBox; objectName: "topKBox"; from: 0; to: 30; enabled: toolRoutingSwitch.checked }
                                }
                                ColumnLayout {
                                    spacing: 4
                                    FieldLabel { text: "Turn token cap (0 = off)"; Layout.topMargin: 0 }
                                    StyledSpin { id: tokenCapBox; objectName: "tokenCapBox"; from: 0; to: 500000; stepSize: 1000; implicitWidth: 132 }
                                }
                                Item { Layout.fillWidth: true }
                            }
                            Hint { text: "Keeps the system prompt cache-stable and trims tool schemas by ~68% on average. Set Extra routed tools higher if you use many MCP tools together." }
                        }
                        Item { Layout.fillHeight: true }
                    }
                }

                // ---- 1: Control & Safety ----
                ScrollView {
                    id: tabScroll1
                    clip: true
                    contentWidth: availableWidth
                    ColumnLayout {
                        width: tabScroll1.availableWidth
                        spacing: 12

                        SectionCard {
                            title: "Shell Safety"
                            FieldLabel { text: "Ask before running shell commands"; Layout.topMargin: 0 }
                            StyledCombo {
                                id: shellBox
                                objectName: "shellBox"
                                model: ["Only risky ones (deleting, admin rights, uninstalling...)", "Anything that changes the system", "Every command"]
                            }
                            Hint { text: "Destructive commands such as rm -rf / are always blocked. Every command is recorded in the audit log." }
                        }

                        SectionCard {
                            title: "Mouse, Keyboard & Accessibility"
                            StyledSwitch {
                                id: computerSwitch
                                objectName: "computerSwitch"
                                text: "Let Friday use the mouse and keyboard"
                            }
                            StyledCombo {
                                id: computerBox
                                objectName: "computerBox"
                                enabled: computerSwitch.checked
                                model: ["Ask before sending, buying, deleting, Enter and closing keys", "Ask before every click, key and typing"]
                            }
                            StyledSwitch {
                                id: a11ySwitch
                                objectName: "a11ySwitch"
                                text: "Try accessibility tree / DOM before vision when clicking"
                                enabled: computerSwitch.checked
                            }
                            Hint { text: "Resolves labeled buttons, links and inputs directly (0 vision tokens, works with text-only models) and falls back to the vision model. Not available under Wayland." }
                        }

                        SectionCard {
                            title: "Web Search"
                            FieldLabel { text: "Search engine"; Layout.topMargin: 0 }
                            StyledCombo {
                                id: searchBox
                                objectName: "searchBox"
                                model: ["Auto (tries several engines)", "DuckDuckGo", "Brave", "Startpage", "Yahoo", "Mojeek", "Wikipedia only"]
                            }
                            Hint { text: "No API key needed. If a preferred engine refuses automated searches, Friday falls back to Auto." }
                        }
                        Item { Layout.fillHeight: true }
                    }
                }

                // ---- 2: Voice ----
                ScrollView {
                    id: tabScroll2
                    clip: true
                    contentWidth: availableWidth
                    ColumnLayout {
                        width: tabScroll2.availableWidth
                        spacing: 12

                        SectionCard {
                            title: "Text-to-Speech Engine"
                            StyledSwitch { id: speakSwitch; objectName: "speakSwitch"; text: "Speak replies aloud" }
                            FieldLabel { text: "Voice engine" }
                            StyledCombo {
                                id: engineBox
                                objectName: "engineBox"
                                model: ["Piper: fast and small", "Kokoro: more natural, slower (~" + (info.kokoro_download_mb || 350) + " MB download once)"]
                            }
                            Hint {
                                text: engineBox.currentIndex === 1
                                      ? "Kokoro sounds more natural but uses more CPU. "
                                        + (info.kokoro_installed ? "Installed." : "Downloads when you save; keeps current voice until ready.")
                                      : "Piper starts instantly and runs smoothly on any machine."
                            }
                            FieldLabel { text: engineBox.currentIndex === 1 ? "Kokoro voice" : "Piper voice id" }
                            StyledCombo {
                                id: kokoroBox
                                objectName: "kokoroBox"
                                visible: engineBox.currentIndex === 1
                            }
                            StyledCombo {
                                id: voiceBox
                                objectName: "voiceBox"
                                editable: true
                                visible: engineBox.currentIndex === 0
                            }
                            Hint {
                                visible: engineBox.currentIndex === 1
                                text: "bf = British female, af = American female, bm / am = male. Default: bf_emma."
                            }
                            Hint {
                                visible: engineBox.currentIndex === 0
                                text: "Installed: " + (info.installed_voices && info.installed_voices.length ? info.installed_voices.join(", ") : "none yet")
                                      + ". Others download on save."
                            }
                        }

                        SectionCard {
                            title: "Output & Speed"
                            RowLayout {
                                Layout.fillWidth: true
                                FieldLabel { text: "Speech speed"; Layout.topMargin: 0; Layout.fillWidth: true }
                                Pill { text: speedSlider.value.toFixed(2) + "x"; tone: "#6da8eb" }
                            }
                            Slider {
                                id: speedSlider
                                objectName: "speedSlider"
                                Layout.fillWidth: true
                                from: 0.6; to: 1.6; stepSize: 0.05
                                onMoved: root.markDirty()
                            }
                            FieldLabel { text: "Speakers" }
                            StyledCombo { id: outBox; objectName: "outBox" }
                            Hint { text: "Where Friday's voice plays. Applies from the next sentence." }
                        }
                        Item { Layout.fillHeight: true }
                    }
                }

                // ---- 3: Listening ----
                ScrollView {
                    id: tabScroll3
                    clip: true
                    contentWidth: availableWidth
                    ColumnLayout {
                        width: tabScroll3.availableWidth
                        spacing: 12

                        SectionCard {
                            title: "Microphone & Interrupts"
                            FieldLabel { text: "Microphone"; Layout.topMargin: 0 }
                            StyledCombo { id: inBox; objectName: "inBox" }
                            StyledSwitch { id: bargeSwitch; objectName: "bargeSwitch"; text: "Let me interrupt Friday by saying her name" }
                            Hint { text: "While she speaks, saying \"Friday\" interrupts and listens, \"stop\" halts everything, and \"yes\"/\"no\" answers her question." }
                        }

                        SectionCard {
                            title: "Speech Recognition"
                            RowLayout {
                                Layout.fillWidth: true
                                spacing: 10
                                ColumnLayout {
                                    Layout.fillWidth: true
                                    spacing: 4
                                    FieldLabel { text: "STT model"; Layout.topMargin: 0 }
                                    StyledCombo { id: sttBox; objectName: "sttBox" }
                                }
                                ColumnLayout {
                                    Layout.fillWidth: true
                                    spacing: 4
                                    FieldLabel { text: "Language"; Layout.topMargin: 0 }
                                    StyledCombo { id: langBox; objectName: "langBox" }
                                }
                            }
                            Hint { text: "Bigger models are more accurate but slower ('base.en' is a solid default). 'auto' needs a model without '.en'." }
                            FieldLabel { text: "Wake words (comma separated)" }
                            Field { id: wakeField; objectName: "wakeField" }
                            Hint { text: "Add phonetic variants if speech recognition mishears 'Friday'." }
                        }
                        Item { Layout.fillHeight: true }
                    }
                }

                // ---- 4: Interface ----
                ScrollView {
                    id: tabScroll4
                    clip: true
                    contentWidth: availableWidth
                    ColumnLayout {
                        width: tabScroll4.availableWidth
                        spacing: 12

                        SectionCard {
                            title: "HUD Style & Preview"
                            Hint { text: "Click a style to select it. Previews animate live while this tab is open — press Save to apply." }

                            GridLayout {
                                id: hudStyleBox
                                objectName: "hudStyleBox"
                                property int currentIndex: 0
                                readonly property var keys: info.hud_styles || ["reactor", "orb", "compact", "minimal"]
                                readonly property var cards: [
                                    { key: "reactor", name: "Arc Reactor",  sub: "Full animated HUD" },
                                    { key: "orb",     name: "Glowing Orb",  sub: "Clean breathing rings" },
                                    { key: "compact", name: "Compact Bar",  sub: "Horizontal corner bar" },
                                    { key: "minimal", name: "Minimal Pill", sub: "Ultra-light, battery friendly" }
                                ]
                                readonly property bool animatePreviews: root.visible && root.currentTab === 4
                                Layout.fillWidth: true
                                columns: 2
                                rowSpacing: 10
                                columnSpacing: 10

                                Repeater {
                                    model: hudStyleBox.cards
                                    delegate: Rectangle {
                                        required property var modelData
                                        required property int index
                                        readonly property bool selected: hudStyleBox.currentIndex === index
                                        Layout.fillWidth: true
                                        implicitHeight: 118
                                        radius: 9
                                        color: selected ? "#112a4d" : (cardMouse.containsMouse ? "#0f2340" : "#081526")
                                        border.width: selected ? 2 : 1
                                        border.color: selected ? "#4c9aff" : (cardMouse.containsMouse ? "#2f5787" : "#1c3657")
                                        Behavior on color { ColorAnimation { duration: 120 } }

                                        // Bottom-right selected badge (never overlaps the preview widget!)
                                        Pill {
                                            visible: parent.selected
                                            anchors.bottom: parent.bottom
                                            anchors.right: parent.right
                                            anchors.margins: 8
                                            text: "Selected"
                                            tone: "#6ee7a0"
                                        }

                                        // ---- Live Mini Preview Area ----
                                        Item {
                                            id: previewStage
                                            anchors.top: parent.top
                                            anchors.left: parent.left
                                            anchors.right: parent.right
                                            anchors.topMargin: 12
                                            height: 60
                                            clip: true

                                            // 0: Arc Reactor mini live animation
                                            Item {
                                                visible: modelData.key === "reactor"
                                                anchors.centerIn: parent
                                                width: 58; height: 58
                                                property real spin: 0
                                                NumberAnimation on spin {
                                                    running: hudStyleBox.animatePreviews && modelData.key === "reactor"
                                                    from: 0; to: 360; duration: 4800; loops: Animation.Infinite
                                                }
                                                Rectangle {
                                                    anchors.centerIn: parent
                                                    width: 54; height: 54; radius: 27
                                                    color: "transparent"
                                                    border.width: 1; border.color: "#4435e0ff"
                                                }
                                                Item {
                                                    anchors.centerIn: parent
                                                    width: 44; height: 44
                                                    rotation: parent.spin
                                                    Repeater {
                                                        model: 12
                                                        Rectangle {
                                                            x: 21; y: 1; width: 2; height: index % 3 === 0 ? 6 : 3
                                                            color: "#35e0ff"
                                                            opacity: index % 3 === 0 ? 0.95 : 0.45
                                                            transform: Rotation { origin.x: 1; origin.y: 21; angle: index * 30 }
                                                        }
                                                    }
                                                }
                                                Rectangle {
                                                    anchors.centerIn: parent
                                                    width: 28; height: 28; radius: 14
                                                    color: "transparent"
                                                    border.width: 2.5; border.color: "#35e0ff"
                                                    rotation: -parent.spin * 1.4
                                                    Rectangle { x: -2; y: 11; width: 6; height: 6; radius: 3; color: "#081526" }
                                                    Rectangle { x: 24; y: 11; width: 6; height: 6; radius: 3; color: "#081526" }
                                                }
                                                Rectangle {
                                                    anchors.centerIn: parent
                                                    width: 14; height: 14; radius: 7
                                                    gradient: Gradient {
                                                        GradientStop { position: 0.0; color: "#ffffff" }
                                                        GradientStop { position: 0.7; color: "#35e0ff" }
                                                        GradientStop { position: 1.0; color: "#443a8dff" }
                                                    }
                                                }
                                            }

                                            // 1: Glowing Orb mini live animation
                                            Item {
                                                visible: modelData.key === "orb"
                                                anchors.centerIn: parent
                                                width: 58; height: 58
                                                property real pulse: 1.0
                                                SequentialAnimation on pulse {
                                                    running: hudStyleBox.animatePreviews && modelData.key === "orb"
                                                    loops: Animation.Infinite
                                                    NumberAnimation { to: 1.14; duration: 1200; easing.type: Easing.InOutSine }
                                                    NumberAnimation { to: 0.90; duration: 1200; easing.type: Easing.InOutSine }
                                                }
                                                Rectangle {
                                                    anchors.centerIn: parent
                                                    width: 50 * parent.pulse; height: width; radius: width / 2
                                                    color: "#227dff9b"
                                                    border.width: 1.2; border.color: "#887dff9b"
                                                }
                                                Rectangle {
                                                    anchors.centerIn: parent
                                                    width: 28 * parent.pulse; height: width; radius: width / 2
                                                    gradient: Gradient {
                                                        GradientStop { position: 0.0; color: "#ffffff" }
                                                        GradientStop { position: 0.5; color: "#7dff9b" }
                                                        GradientStop { position: 1.0; color: "#443a8dff" }
                                                    }
                                                }
                                            }

                                            // 2: Compact Bar mini live animation (ring orb + 2-row glass card)
                                            Rectangle {
                                                visible: modelData.key === "compact"
                                                anchors.centerIn: parent
                                                width: 162; height: 50; radius: 10
                                                color: "#09182b"
                                                border.width: 1; border.color: "#6635e0ff"
                                                Column {
                                                    anchors.fill: parent
                                                    anchors.margins: 7
                                                    spacing: 5
                                                    Row {
                                                        spacing: 7
                                                        Rectangle {
                                                            width: 16; height: 16; radius: 8
                                                            color: "#2235e0ff"; border.width: 1.2; border.color: "#35e0ff"
                                                            Rectangle {
                                                                anchors.centerIn: parent; width: 6; height: 6; radius: 3; color: "#35e0ff"
                                                                SequentialAnimation on opacity {
                                                                    running: hudStyleBox.animatePreviews && modelData.key === "compact"
                                                                    loops: Animation.Infinite
                                                                    NumberAnimation { to: 0.3; duration: 550 }
                                                                    NumberAnimation { to: 1.0; duration: 550 }
                                                                }
                                                            }
                                                        }
                                                        Column {
                                                            anchors.verticalCenter: parent.verticalCenter
                                                            spacing: 2
                                                            Rectangle { width: 58; height: 4; radius: 2; color: "#35e0ff" }
                                                            Rectangle { width: 84; height: 3; radius: 1.5; color: "#8fb4dd"; opacity: 0.7 }
                                                        }
                                                    }
                                                    Rectangle { width: parent.width; height: 15; radius: 6; color: "#0f2440"; border.width: 1; border.color: "#284c78" }
                                                }
                                            }

                                            // 3: Minimal Pill mini live animation (Dynamic Island with 3-bar equalizer)
                                            Rectangle {
                                                visible: modelData.key === "minimal"
                                                anchors.centerIn: parent
                                                width: 166; height: 34; radius: 17
                                                color: "#09182b"
                                                border.width: 1; border.color: "#77ffb347"
                                                Row {
                                                    anchors.fill: parent
                                                    anchors.leftMargin: 12; anchors.rightMargin: 10
                                                    spacing: 8
                                                    Row {
                                                        anchors.verticalCenter: parent.verticalCenter
                                                        spacing: 2.5
                                                        Repeater {
                                                            model: 3
                                                            Rectangle {
                                                                property real pulse: 1.0
                                                                anchors.verticalCenter: parent.verticalCenter
                                                                width: 2.5; height: (index === 1 ? 13 : 7) * pulse; radius: 1.2
                                                                color: "#ffb347"
                                                                SequentialAnimation on pulse {
                                                                    running: hudStyleBox.animatePreviews && modelData.key === "minimal"
                                                                    loops: Animation.Infinite
                                                                    NumberAnimation { to: 0.5; duration: 360 + index * 100 }
                                                                    NumberAnimation { to: 1.2; duration: 360 + index * 100 }
                                                                }
                                                            }
                                                        }
                                                    }
                                                    Rectangle { width: 78; height: 5; radius: 2.5; color: "#cfe4ff"; opacity: 0.75; anchors.verticalCenter: parent.verticalCenter }
                                                    Rectangle { width: 16; height: 16; radius: 8; color: "#2563c4"; anchors.verticalCenter: parent.verticalCenter }
                                                }
                                            }
                                        }

                                        Column {
                                            anchors.left: parent.left
                                            anchors.right: parent.right
                                            anchors.bottom: parent.bottom
                                            anchors.margins: 10
                                            anchors.topMargin: 0
                                            spacing: 1
                                            Label {
                                                text: modelData.name
                                                color: selected ? "#ffffff" : "#dcebff"
                                                font.pixelSize: 12
                                                font.weight: Font.DemiBold
                                            }
                                            Label {
                                                text: modelData.sub
                                                color: "#6c8db3"
                                                font.pixelSize: 10
                                            }
                                        }

                                        MouseArea {
                                            id: cardMouse
                                            anchors.fill: parent
                                            hoverEnabled: true
                                            cursorShape: Qt.PointingHandCursor
                                            onClicked: {
                                                hudStyleBox.currentIndex = index
                                                root.markDirty()
                                            }
                                        }
                                    }
                                }
                            }
                        }

                        SectionCard {
                            title: "HUD Label & Status Pill"
                            RowLayout {
                                Layout.fillWidth: true
                                spacing: 10
                                ColumnLayout {
                                    Layout.fillWidth: true
                                    spacing: 4
                                    FieldLabel { text: "Assistant name (HUD & prompt; app stays Friday)"; Layout.topMargin: 0 }
                                    Field {
                                        id: assistantNameField
                                        objectName: "assistantNameField"
                                        placeholderText: "F.R.I.D.A.Y"
                                        maximumLength: 24
                                    }
                                }
                                Rectangle {
                                    Layout.alignment: Qt.AlignBottom
                                    implicitWidth: pillPreviewRow.implicitWidth + 24
                                    implicitHeight: 34
                                    radius: 17
                                    color: "#09182b"
                                    border.width: 1
                                    border.color: (showNameSwitch.checked || showStateSwitch.checked) ? "#2d6cb8" : "#1c314d"
                                    Row {
                                        id: pillPreviewRow
                                        anchors.centerIn: parent
                                        spacing: 7
                                        Rectangle {
                                            visible: showNameSwitch.checked || showStateSwitch.checked
                                            width: 7; height: 7; radius: 4
                                            anchors.verticalCenter: parent.verticalCenter
                                            color: "#3a8dff"
                                        }
                                        Text {
                                            property string n: (assistantNameField.text || "F.R.I.D.A.Y").trim()
                                            text: (showNameSwitch.checked && showStateSwitch.checked) ? n + "  \u00b7  IDLE"
                                                  : showNameSwitch.checked ? n
                                                  : showStateSwitch.checked ? "IDLE"
                                                  : "Pill hidden"
                                            color: (showNameSwitch.checked || showStateSwitch.checked) ? "#3a8dff" : "#567294"
                                            font.family: bridge.monoFont
                                            font.pixelSize: 11
                                            font.weight: Font.DemiBold
                                            font.letterSpacing: 1.2
                                        }
                                    }
                                }
                            }
                            StyledSwitch { id: showNameSwitch; objectName: "showNameSwitch"; text: "Show assistant name" }
                            StyledSwitch { id: showStateSwitch; objectName: "showStateSwitch"; text: "Show status (IDLE, LISTENING, THINKING, SPEAKING)" }
                            StyledSwitch { id: showUsageSwitch; objectName: "showUsageSwitch"; text: "Show live token & efficiency pill" }
                            StyledSwitch { id: showTranscriptSwitch; objectName: "showTranscriptSwitch"; text: "Show spoken reply text on the HUD (errors still show)" }
                        }

                        SectionCard {
                            title: "Text Bar & Shortcuts"
                            FieldLabel { text: "Text bar mode"; Layout.topMargin: 0 }
                            StyledCombo { id: barBox; objectName: "barBox" }
                            RowLayout {
                                Layout.fillWidth: true
                                spacing: 10
                                ColumnLayout {
                                    Layout.fillWidth: true
                                    spacing: 4
                                    FieldLabel { text: "Text bar shortcut" }
                                    Field { id: barKeyField; objectName: "barKeyField"; placeholderText: "<ctrl>+<shift>+<f9>" }
                                }
                                ColumnLayout {
                                    Layout.fillWidth: true
                                    spacing: 4
                                    FieldLabel { text: "Stop shortcut" }
                                    Field { id: stopKeyField; objectName: "stopKeyField"; placeholderText: "<ctrl>+<shift>+<f12>" }
                                }
                            }
                            Hint { text: "Leave a shortcut empty to disable it. Changes apply right after saving." }
                        }

                        SectionCard {
                            title: "Startup, Context & Updates"
                            StyledSwitch { id: autostartSwitch; objectName: "autostartSwitch"; text: "Start Friday when I log in" }
                            StyledSwitch { id: windowSwitch; objectName: "windowSwitch"; text: "Share active window title so \"close this\" works" }
                            Hint { text: "Password managers only share their app name, never the title." }
                            StyledSwitch { id: updateSwitch; objectName: "updateSwitch"; text: "Notify me when a new Friday release is out" }
                            Hint { text: "Checks GitHub Releases once a day. Never auto-downloads or installs." }
                        }
                        Item { Layout.fillHeight: true }
                    }
                }

                // ---- 5: Personality ----
                ScrollView {
                    id: tabScroll5
                    clip: true
                    contentWidth: availableWidth
                    ColumnLayout {
                        width: tabScroll5.availableWidth
                        spacing: 12

                        SectionCard {
                            title: "Character"
                            FieldLabel { text: "Preset"; Layout.topMargin: 0 }
                            StyledCombo {
                                id: presetBox
                                objectName: "presetBox"
                                textRole: "label"
                                onActivated: root.applyPreset(currentIndex)
                            }
                            FieldLabel { text: "Behaviour description (editing switches to Custom)" }
                            TextArea {
                                id: behaviourArea
                                objectName: "behaviourArea"
                                Layout.fillWidth: true
                                Layout.preferredHeight: 100
                                wrapMode: TextArea.Wrap
                                color: "#e2f0ff"
                                selectionColor: "#2563c4"
                                font.pixelSize: 12
                                background: Rectangle {
                                    radius: 7
                                    color: "#0e223d"
                                    border.width: 1
                                    border.color: behaviourArea.activeFocus ? "#4c9aff" : "#223f63"
                                }
                                onTextChanged: root.behaviourEdited()
                            }
                            RowLayout {
                                Layout.fillWidth: true
                                spacing: 10
                                ColumnLayout {
                                    Layout.fillWidth: true
                                    spacing: 4
                                    FieldLabel { text: "Humour" }
                                    StyledCombo { id: humourBox; objectName: "humourBox"; textRole: "label"; onActivated: root.updateGreeting() }
                                }
                                ColumnLayout {
                                    Layout.fillWidth: true
                                    spacing: 4
                                    FieldLabel { text: "Reply length" }
                                    StyledCombo { id: lengthBox; objectName: "lengthBox"; textRole: "label" }
                                }
                            }
                        }

                        SectionCard {
                            title: "Greeting Preview"
                            FieldLabel { text: "Address me as"; Layout.topMargin: 0 }
                            Field {
                                id: addressField
                                objectName: "addressField"
                                placeholderText: "sir, boss, your name... (empty = no name)"
                                onTextChanged: root.updateGreeting()
                            }
                            Rectangle {
                                Layout.fillWidth: true
                                implicitHeight: greetingPreview.implicitHeight + 18
                                radius: 7
                                color: "#09182b"
                                border.width: 1
                                border.color: "#1b3a61"
                                Label {
                                    id: greetingPreview
                                    objectName: "greetingPreview"
                                    anchors.fill: parent
                                    anchors.margins: 9
                                    wrapMode: Text.WordWrap
                                    color: "#8fd0ff"
                                    font.italic: true
                                    font.pixelSize: 13
                                }
                            }
                            Hint { text: "Tone never overrides safety: errors, risks and confirmation questions always stay plain and serious." }
                        }
                        Item { Layout.fillHeight: true }
                    }
                }

                // ---- 6: Prompt ----
                ColumnLayout {
                    spacing: 10
                    SectionCard {
                        Layout.fillHeight: true
                        title: "System Prompt"
                        Hint { text: "Defines how Friday operates tools, safety and answers. Tone lives in Personality. Note: keeping this prompt concise saves tokens on every call." }
                        ScrollView {
                            Layout.fillWidth: true
                            Layout.fillHeight: true
                            clip: true
                            TextArea {
                                id: promptArea
                                objectName: "promptArea"
                                wrapMode: TextArea.Wrap
                                color: "#e2f0ff"
                                selectionColor: "#2563c4"
                                font.family: bridge.monoFont
                                font.pixelSize: 12
                                onTextChanged: root.markDirty()
                                background: Rectangle {
                                    radius: 7
                                    color: "#0e223d"
                                    border.width: 1
                                    border.color: promptArea.activeFocus ? "#4c9aff" : "#223f63"
                                }
                            }
                        }
                        RowLayout {
                            Layout.fillWidth: true
                            Label {
                                text: promptArea.text.length + " chars (~" + Math.round(promptArea.text.length / 4) + " tok)"
                                color: "#6282a6"
                                font.family: bridge.monoFont
                                font.pixelSize: 11
                            }
                            Item { Layout.fillWidth: true }
                            ActionButton {
                                text: "Reset to default"
                                onClicked: { promptArea.text = info.default_system_prompt; root.markDirty() }
                            }
                        }
                    }
                }

                // ---- 7: MCP Servers ----
                ScrollView {
                    id: tabScroll7
                    clip: true
                    contentWidth: availableWidth
                    ColumnLayout {
                        width: tabScroll7.availableWidth
                        spacing: 10

                        Hint {
                            text: "Add external MCP servers by command (e.g. npx -y @modelcontextprotocol/server-filesystem ~/Documents) or Streamable HTTP URL. With tool routing enabled, MCP tools load on demand without bloating every request."
                        }

                        Repeater {
                            id: mcpRepeater
                            objectName: "mcpRepeater"
                            model: root.mcpList
                            delegate: SectionCard {
                                required property var modelData
                                required property int index
                                property var live: root.mcpLive[modelData.name] || {}

                                RowLayout {
                                    Layout.fillWidth: true
                                    spacing: 8
                                    Field {
                                        Layout.fillWidth: false
                                        Layout.preferredWidth: 150
                                        placeholderText: "server name"
                                        text: modelData.name
                                        onTextEdited: root.mcpList[index].name = text
                                    }
                                    Pill {
                                        text: !modelData.name ? "New"
                                              : live.status === "connected" ? live.tools + " tools"
                                              : live.status === "error" ? "Error"
                                              : live.status === "off" ? "Off"
                                              : live.status === "starting" ? "Starting"
                                              : "Pending"
                                        tone: live.status === "error" ? "#ff8a8a"
                                              : live.status === "connected" ? "#6ee7a0"
                                              : live.status === "starting" ? "#ffb85c"
                                              : "#6d8fb5"
                                    }
                                    Item { Layout.fillWidth: true }
                                    StyledSwitch {
                                        Layout.fillWidth: false
                                        text: "Enabled"
                                        checked: modelData.enabled
                                        onToggled: root.mcpList[index].enabled = checked
                                    }
                                    ActionButton {
                                        text: "Remove"
                                        implicitHeight: 30
                                        onClicked: {
                                            var list = root.mcpList.slice()
                                            list.splice(index, 1)
                                            root.mcpList = list
                                            root.markDirty()
                                        }
                                    }
                                }
                                Field {
                                    placeholderText: "command that starts it, or https://... URL"
                                    text: modelData.target
                                    onTextEdited: root.mcpList[index].target = text
                                }
                                RowLayout {
                                    Layout.fillWidth: true
                                    spacing: 8
                                    Label { text: "Ask first:"; color: "#8eb2db"; font.pixelSize: 12 }
                                    StyledCombo {
                                        model: ["Before tools that could change or delete things", "Before every tool"]
                                        currentIndex: modelData.confirm === "always" ? 1 : 0
                                        onActivated: root.mcpList[index].confirm = currentIndex === 1 ? "always" : "destructive"
                                    }
                                }
                                Label {
                                    visible: live.status === "error" && !!live.error
                                    Layout.fillWidth: true
                                    wrapMode: Text.WordWrap
                                    color: "#ff8a8a"
                                    font.pixelSize: 11
                                    text: live.error || ""
                                }
                            }
                        }

                        ActionButton {
                            objectName: "addMcpButton"
                            text: "+ Add MCP server"
                            onClicked: {
                                root.mcpList = root.mcpList.concat([{ name: "", target: "", enabled: true, confirm: "destructive" }])
                                root.markDirty()
                            }
                        }
                        Item { Layout.fillHeight: true }
                    }
                }
            }

            // Sticky Footer
            Rectangle {
                Layout.fillWidth: true
                implicitHeight: footerCol.implicitHeight + 20
                color: "#06101e"
                Rectangle {
                    anchors.top: parent.top
                    anchors.left: parent.left
                    anchors.right: parent.right
                    height: 1
                    color: "#162d4a"
                }
                ColumnLayout {
                    id: footerCol
                    anchors.fill: parent
                    anchors.margins: 10
                    anchors.leftMargin: 20
                    anchors.rightMargin: 20
                    spacing: 6

                    Label {
                        objectName: "updateLink"
                        Layout.fillWidth: true
                        visible: !!(info.update && info.update.version)
                        text: visible ? "Friday " + info.update.version + " is available: <a href=\"" + info.update.url
                                        + "\" style=\"color:#6fb4ff\">download it</a>" : ""
                        textFormat: Text.RichText
                        color: "#8fb4dd"
                        font.pixelSize: 11
                        onLinkActivated: function (link) { Qt.openUrlExternally(link) }
                        MouseArea { anchors.fill: parent; acceptedButtons: Qt.NoButton; cursorShape: parent.hoveredLink ? Qt.PointingHandCursor : Qt.ArrowCursor }
                    }

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 10
                        Label {
                            id: status
                            Layout.fillWidth: true
                            wrapMode: Text.WordWrap
                            font.pixelSize: 12
                            color: "#6ee7a0"
                            text: ""
                        }
                        ActionButton {
                            text: "Revert"
                            enabled: root.dirty
                            onClicked: root.reload()
                        }
                        ActionButton {
                            id: saveButton
                            objectName: "saveButton"
                            primary: true
                            text: "Save"
                            onClicked: root.saveNow()
                        }
                    }

                    Label {
                        Layout.fillWidth: true
                        text: bridge.about + "  \u00b7  " + (info.config_file || "")
                        color: "#4d6b8f"
                        font.pixelSize: 10
                        elide: Text.ElideMiddle
                    }
                }
            }
        }
        }

        // Bottom-right corner resize grip for the frameless window.
        Item {
            anchors.right: parent.right
            anchors.bottom: parent.bottom
            width: 16
            height: 16
            Canvas {
                anchors.fill: parent
                onPaint: {
                    var c = getContext("2d")
                    c.reset()
                    c.strokeStyle = "#3a5d87"
                    c.lineWidth = 1.4
                    c.beginPath()
                    c.moveTo(6, 14); c.lineTo(14, 6)
                    c.moveTo(10, 14); c.lineTo(14, 10)
                    c.stroke()
                }
            }
            MouseArea {
                anchors.fill: parent
                cursorShape: Qt.SizeFDiagCursor
                onPressed: root.startSystemResize(Qt.BottomEdge | Qt.RightEdge)
            }
        }
    }
}
