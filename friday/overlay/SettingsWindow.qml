import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

ApplicationWindow {
    id: root
    title: "Friday Settings"
    width: 620
    height: 680
    visible: false
    flags: Qt.Dialog | Qt.WindowStaysOnTopHint
    color: "#0b1a2e"

    palette.window: "#0b1a2e"
    palette.windowText: "#d8ecff"
    palette.base: "#10223c"
    palette.text: "#d8ecff"
    palette.button: "#17335c"
    palette.buttonText: "#d8ecff"
    palette.highlight: "#1d4f91"
    palette.highlightedText: "#ffffff"
    palette.placeholderText: "#6f8fb0"

    property var info: ({ providers: {}, provider_names: [], voices: [], stt_models: [],
                          stt_languages: [], text_bar_modes: [] })
    property var mcpList: []      // servers being edited: [{name, target, enabled, confirm}]
    property var mcpLive: ({})    // name -> {status, error, tools}, refreshed while the MCP tab is open
    readonly property var engines: ["auto", "duckduckgo", "brave", "startpage", "yahoo", "mojeek", "wikipedia"]
    readonly property var barLabels: ({ always: "Always visible", hotkey: "Show with a shortcut", hidden: "Hidden (voice only)" })

    function open() {
        reload()
        show()
        raise()
        requestActivate()
    }

    // "System default" first, then the devices. A saved device that is unplugged stays selectable.
    function deviceModel(names, saved) {
        var list = ["System default"].concat(names)
        if (saved !== "" && list.indexOf(saved) < 0) list.push(saved)
        return list
    }
    function deviceValue(box) { return box.currentIndex <= 0 ? "" : box.model[box.currentIndex] }

    property bool loadingPersonality: false

    function keyIndex(items, key) {
        for (var i = 0; i < items.length; i++) if (items[i].key === key) return i
        return 0
    }

    function applyPreset(index) {
        var p = info.personality_presets[index]
        if (p.key !== "custom") {   // custom keeps whatever text is there, as a starting point
            loadingPersonality = true
            behaviourArea.text = p.description
            loadingPersonality = false
        }
        humourBox.currentIndex = keyIndex(info.humour_levels, p.humour)
        lengthBox.currentIndex = keyIndex(info.reply_lengths, p.length)
        updateGreeting()
    }

    // Typing your own description switches the preset to Custom.
    function behaviourEdited() {
        if (loadingPersonality || !info.personality_presets) return
        var p = info.personality_presets[presetBox.currentIndex]
        if (p && p.key !== "custom" && behaviourArea.text !== p.description)
            presetBox.currentIndex = keyIndex(info.personality_presets, "custom")
    }

    function updateGreeting() {
        if (!info.personality_presets) return
        var p = info.personality_presets[presetBox.currentIndex]
        greetingPreview.text = "Greeting: \u201c" + bridge.previewGreeting(p ? p.key : "friday", addressField.text) + "\u201d"
    }

    function refreshMcp(servers) {
        var live = {}
        for (var i = 0; i < servers.length; i++) live[servers[i].name] = servers[i]
        mcpLive = live
    }

    Timer {
        interval: 1500
        repeat: true
        running: root.visible && tabs.currentIndex === 6
        onTriggered: root.refreshMcp(bridge.mcpStatus())
    }

    function indexOr0(list, value) { var i = list.indexOf(value); return i < 0 ? 0 : i }

    function reload() {
        info = bridge.settingsState()
        providerBox.model = info.provider_names
        providerBox.currentIndex = indexOr0(info.provider_names, info.provider)
        fill(providerBox.currentText)
        roundsBox.value = info.max_tool_rounds
        shellBox.currentIndex = Math.max(0, ["risky", "changes", "always"].indexOf(info.shell_confirm))
        computerSwitch.checked = info.computer_enabled
        computerBox.currentIndex = info.computer_confirm === "always" ? 1 : 0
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
        barKeyField.text = info.text_bar_hotkey
        stopKeyField.text = info.stop_hotkey

        promptArea.text = info.system_prompt
        status.text = ""
    }

    // Show the saved values for one provider.
    function fill(name) {
        var p = info.providers[name]
        if (!p) return
        setChoices(modelBox, [], p.model)
        setChoices(visionBox, [], p.vision_model)
        modelStatus.text = ""
        keyField.text = ""
        keyLabel.text = p.api_key_env !== "" ? "API key  (" + p.api_key_env + ")" : "API key"
        keyField.enabled = p.api_key_env !== ""
        keyField.placeholderText = p.api_key_env === "" ? "Not needed for this provider"
            : (p.has_key ? "Saved. Leave blank to keep it." : "Paste your API key")
        if (p.api_key_env === "" || p.has_key) loadModels(false)   // no key yet: wait for the user to paste one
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
        modelStatus.color = "#5f7fa3"
        modelStatus.text = "Loading models from " + providerBox.currentText + "..."
        bridge.fetchModels(providerBox.currentText, keyField.text, force === true)
    }

    Connections {
        target: bridge
        function onModelsFetched(provider, models, visionModels, error) {
            if (provider !== providerBox.currentText) return   // the user switched provider meanwhile
            if (error !== "") {
                modelStatus.color = "#ff8a8a"
                modelStatus.text = "Couldn't load models: " + error + " You can still type a model name."
                return
            }
            var model = modelBox.editText, vision = visionBox.editText
            setChoices(modelBox, models, model)
            setChoices(visionBox, [""].concat(visionModels), vision)
            if (models.length > 0 && model !== "" && models.indexOf(model) < 0) {
                modelStatus.color = "#ffb347"
                modelStatus.text = "\u201c" + model + "\u201d isn't in " + provider + "'s list for your key any more (retired, "
                    + "or not on your plan). Pick one of the " + models.length + " models offered."
                return
            }
            modelStatus.color = "#7dff9b"
            modelStatus.text = models.length + " models that can use tools. Pick one or type a name. "
                + "Bigger models follow instructions better than small ones."
        }
    }

    component FieldLabel: Label {
        color: "#8fb4dd"
        font.pixelSize: 12
        Layout.topMargin: 8
    }

    component Hint: Label {
        color: "#5f7fa3"
        font.pixelSize: 11
        wrapMode: Text.WordWrap
        Layout.fillWidth: true
    }

    component Field: TextField {
        Layout.fillWidth: true
        color: "#d8ecff"
        selectionColor: "#1d4f91"
        placeholderTextColor: "#6f8fb0"
        font.family: bridge.monoFont
        font.pixelSize: 13
        background: Rectangle {
            radius: 6
            color: parent.enabled ? "#10223c" : "#0d1b30"
            border.width: 1
            border.color: parent.activeFocus ? "#3a8dff" : "#2a4466"
        }
    }

    ColumnLayout {
        anchors.fill: parent
        anchors.margins: 20
        spacing: 8

        Label {
            text: "Settings"
            color: "#d8ecff"
            font.pixelSize: 20
            font.letterSpacing: 2
        }

        TabBar {
            id: tabs
            objectName: "tabs"
            Layout.fillWidth: true
            TabButton { text: "General" }
            TabButton { text: "Voice" }
            TabButton { text: "Listening" }
            TabButton { text: "Interface" }
            TabButton { text: "Personality" }
            TabButton { text: "Prompt" }
            TabButton { text: "MCP" }
        }

        StackLayout {
            Layout.fillWidth: true
            Layout.fillHeight: true
            currentIndex: tabs.currentIndex

            // ---- General ----
            ScrollView {
                id: tabScroll0
                clip: true
                contentWidth: availableWidth
                ColumnLayout {
                    width: tabScroll0.availableWidth
                spacing: 4
                FieldLabel { text: "Language model provider" }
                ComboBox {
                    id: providerBox
                    objectName: "providerBox"
                    Layout.fillWidth: true
                    onActivated: root.fill(currentText)
                }
                FieldLabel { text: "Model" }
                RowLayout {
                    Layout.fillWidth: true
                    ComboBox {
                        id: modelBox
                        objectName: "modelBox"
                        Layout.fillWidth: true
                        editable: true
                    }
                    Button {
                        objectName: "loadModelsButton"
                        text: "Load models"
                        onClicked: root.loadModels(true)
                    }
                }
                Label {
                    id: modelStatus
                    objectName: "modelStatus"
                    Layout.fillWidth: true
                    wrapMode: Text.WordWrap
                    font.pixelSize: 11
                    color: "#5f7fa3"
                }
                FieldLabel { text: "Vision model (reads your screen; leave empty to turn this off)" }
                ComboBox {
                    id: visionBox
                    objectName: "visionBox"
                    Layout.fillWidth: true
                    editable: true
                }
                FieldLabel { id: keyLabel; text: "API key" }
                Field { id: keyField; objectName: "keyField"; echoMode: TextInput.Password }
                FieldLabel { text: "Max steps per request" }
                SpinBox { id: roundsBox; objectName: "roundsBox"; from: 1; to: 20; editable: true }
                Hint { text: "How many steps Friday may take for one request. She knows how many are left; if they run out, she says how far she got and asks whether to continue." }
                FieldLabel { text: "Ask before running shell commands" }
                ComboBox {
                    id: shellBox
                    objectName: "shellBox"
                    Layout.fillWidth: true
                    model: ["Only risky ones (deleting, admin rights, uninstalling...)", "Anything that changes the system", "Every command"]
                }
                Hint { text: "Commands such as rm -rf / are always refused. Every command is logged in the audit log." }
                Switch { id: computerSwitch; objectName: "computerSwitch"; text: "Let Friday use the mouse and keyboard"; Layout.topMargin: 8 }
                ComboBox {
                    id: computerBox
                    objectName: "computerBox"
                    Layout.fillWidth: true
                    enabled: computerSwitch.checked
                    model: ["Ask before sending, buying, deleting, Enter and closing keys", "Ask before every click, key and typing"]
                }
                Hint { text: "Clicking finds things with the vision model, so it needs one. Not available under Wayland." }
                FieldLabel { text: "Web search engine" }
                ComboBox {
                    id: searchBox
                    objectName: "searchBox"
                    Layout.fillWidth: true
                    model: ["Auto (tries several engines)", "DuckDuckGo", "Brave", "Startpage", "Yahoo", "Mojeek", "Wikipedia only"]
                }
                Hint { text: "No key needed. Single engines sometimes refuse automated searches; Friday then falls back to Auto." }
                Item { Layout.fillHeight: true }
            }
            }

            // ---- Voice (what Friday says and how) ----
            ScrollView {
                id: tabScroll1
                clip: true
                contentWidth: availableWidth
                ColumnLayout {
                    width: tabScroll1.availableWidth
                spacing: 4
                FieldLabel { text: "Voice engine" }
                ComboBox {
                    id: engineBox
                    objectName: "engineBox"
                    Layout.fillWidth: true
                    model: ["Piper: fast and small", "Kokoro: more natural, slower (about " + (info.kokoro_download_mb || 350) + " MB, once)"]
                }
                Hint {
                    text: engineBox.currentIndex === 1
                          ? "Kokoro sounds more natural but needs more CPU. It does not laugh or act out emotions. "
                            + (info.kokoro_installed ? "Installed." : "It downloads when you save; Friday keeps her current voice until then.")
                          : "Piper starts instantly and runs on any machine."
                }

                FieldLabel { text: engineBox.currentIndex === 1 ? "Kokoro voice" : "Piper voice (voice id)" }
                ComboBox {
                    id: kokoroBox
                    objectName: "kokoroBox"
                    Layout.fillWidth: true
                    visible: engineBox.currentIndex === 1
                }
                Hint {
                    visible: engineBox.currentIndex === 1
                    text: "bf = British female, af = American female, bm / am = male. bf_emma is the default."
                }
                ComboBox { id: voiceBox; objectName: "voiceBox"; Layout.fillWidth: true; editable: true; visible: engineBox.currentIndex === 0 }
                Hint {
                    visible: engineBox.currentIndex === 0
                    text: "Installed: " + (info.installed_voices && info.installed_voices.length ? info.installed_voices.join(", ") : "none yet")
                          + ". Others download when you save.\nFemale: en_GB-jenny_dioco-medium (default), en_GB-alba-medium, en_US-amy-medium, en_US-lessac-medium."
                          + "\nMale: en_GB-alan-medium, en_GB-northern_english_male-medium, en_US-ryan-medium, en_US-joe-medium."
                }
                FieldLabel { text: "Speech speed: " + speedSlider.value.toFixed(2) + "x" }
                Slider { id: speedSlider; objectName: "speedSlider"; Layout.fillWidth: true; from: 0.6; to: 1.6; stepSize: 0.05 }
                FieldLabel { text: "Speakers" }
                ComboBox { id: outBox; objectName: "outBox"; Layout.fillWidth: true }
                Hint { text: "Where Friday's voice plays. Applies from the next sentence." }
                Switch { id: speakSwitch; objectName: "speakSwitch"; text: "Speak replies aloud"; Layout.topMargin: 8 }
                Item { Layout.fillHeight: true }
            }
            }

            // ---- Listening (what Friday hears) ----
            ScrollView {
                id: tabScroll2
                clip: true
                contentWidth: availableWidth
                ColumnLayout {
                    width: tabScroll2.availableWidth
                spacing: 4
                FieldLabel { text: "Microphone" }
                ComboBox { id: inBox; objectName: "inBox"; Layout.fillWidth: true }
                Hint { text: "Changing it reopens the microphone straight away." }
                Switch { id: bargeSwitch; objectName: "bargeSwitch"; text: "Let me interrupt Friday by saying her name"; Layout.topMargin: 6 }
                Hint {
                    text: "While she talks, saying \"Friday\" stops her and she listens, \"stop\" stops everything, and "
                          + "\"yes\" or \"no\" answers her question. Works best with headphones or the mic away from the "
                          + "speakers; turn it off if her own voice keeps interrupting her."
                }
                FieldLabel { text: "Speech recognition model" }
                ComboBox { id: sttBox; objectName: "sttBox"; Layout.fillWidth: true }
                Hint { text: "Bigger models hear better but are slower. 'base.en' is a good start. A model downloads the first time it is used." }
                FieldLabel { text: "Language" }
                ComboBox { id: langBox; objectName: "langBox"; Layout.fillWidth: true }
                Hint { text: "'auto' needs a model without '.en' in its name." }
                FieldLabel { text: "Wake words (comma separated)" }
                Field { id: wakeField; objectName: "wakeField" }
                Hint { text: "If it keeps mishearing 'Friday', add what it hears instead." }
                Item { Layout.fillHeight: true }
            }
            }

            // ---- Interface ----
            ScrollView {
                id: tabScroll3
                clip: true
                contentWidth: availableWidth
                ColumnLayout {
                    width: tabScroll3.availableWidth
                spacing: 4
                FieldLabel { text: "Text bar" }
                ComboBox { id: barBox; objectName: "barBox"; Layout.fillWidth: true }
                Hint { text: "Where you type commands. 'Show with a shortcut' keeps the HUD clean and opens the bar when you press the shortcut below. You can also open it from the right-click menu." }
                FieldLabel { text: "Text bar shortcut  (example: <ctrl>+<shift>+<f9>)" }
                Field { id: barKeyField; objectName: "barKeyField" }
                FieldLabel { text: "Stop shortcut  (example: <ctrl>+<shift>+<f12>)" }
                Field { id: stopKeyField; objectName: "stopKeyField" }
                Hint { text: "Leave a shortcut empty to turn it off. Shortcuts apply right after you save." }
                Switch { id: autostartSwitch; objectName: "autostartSwitch"; text: "Start Friday when I log in"; Layout.topMargin: 12 }
                Switch { id: windowSwitch; objectName: "windowSwitch"; text: "Tell Friday which window I'm using"; Layout.topMargin: 12 }
                Hint { text: "So \u201cclose this\u201d works. The app name and window title go with each request to your LLM provider. Password managers only send their name." }
                Switch { id: updateSwitch; objectName: "updateSwitch"; text: "Tell me when a new version is out" }
                Hint { text: "Checks GitHub Releases once a day. Nothing is downloaded or installed for you." }
                Item { Layout.fillHeight: true }
            }
            }

            // ---- Personality (how Friday talks) ----
            ScrollView {
                id: tabScroll4
                clip: true
                contentWidth: availableWidth
                ColumnLayout {
                    width: tabScroll4.availableWidth
                    spacing: 4
                    FieldLabel { text: "Personality" }
                    ComboBox {
                        id: presetBox
                        objectName: "presetBox"
                        Layout.fillWidth: true
                        textRole: "label"
                        onActivated: root.applyPreset(currentIndex)
                    }
                    FieldLabel { text: "How Friday behaves (edit it freely; your own text makes it Custom)" }
                    TextArea {
                        id: behaviourArea
                        objectName: "behaviourArea"
                        Layout.fillWidth: true
                        Layout.preferredHeight: 110
                        wrapMode: TextArea.Wrap
                        color: "#d8ecff"
                        selectionColor: "#1d4f91"
                        font.pixelSize: 13
                        background: Rectangle {
                            radius: 6
                            color: "#10223c"
                            border.width: 1
                            border.color: behaviourArea.activeFocus ? "#3a8dff" : "#2a4466"
                        }
                        onTextChanged: root.behaviourEdited()
                    }
                    FieldLabel { text: "Humour" }
                    ComboBox { id: humourBox; objectName: "humourBox"; Layout.fillWidth: true; textRole: "label"; onActivated: root.updateGreeting() }
                    FieldLabel { text: "Reply length" }
                    ComboBox { id: lengthBox; objectName: "lengthBox"; Layout.fillWidth: true; textRole: "label" }
                    FieldLabel { text: "Address me as" }
                    Field {
                        id: addressField
                        objectName: "addressField"
                        placeholderText: "sir, boss, your name... (empty = no name)"
                        onTextChanged: root.updateGreeting()
                    }
                    Label {
                        id: greetingPreview
                        objectName: "greetingPreview"
                        Layout.fillWidth: true
                        Layout.topMargin: 6
                        wrapMode: Text.WordWrap
                        color: "#8fd0ff"
                        font.italic: true
                        font.pixelSize: 13
                    }
                    Hint {
                        text: "Personality changes how Friday talks, never what she does. Whatever you pick, she won't joke "
                              + "about errors or risks, or when you seem stressed, and her yes/no questions stay plain. "
                              + "How she operates (tools, safety) is in the Prompt tab."
                    }
                    Item { Layout.fillHeight: true }
                }
            }

            // ---- Prompt ----
            ColumnLayout {
                spacing: 6
                FieldLabel { text: "System prompt: how Friday operates" }
                Hint { text: "How Friday operates: using tools, the computer and safety. Her tone and humour are in the Personality tab. Keep the parts about tools, or she may stop using them." }
                ScrollView {
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    clip: true
                    TextArea {
                        id: promptArea
                        objectName: "promptArea"
                        wrapMode: TextArea.Wrap
                        color: "#d8ecff"
                        selectionColor: "#1d4f91"
                        font.family: bridge.monoFont
                        font.pixelSize: 12
                        background: Rectangle {
                            radius: 6
                            color: "#10223c"
                            border.width: 1
                            border.color: promptArea.activeFocus ? "#3a8dff" : "#2a4466"
                        }
                    }
                }
                Button {
                    text: "Reset to default"
                    flat: true
                    onClicked: promptArea.text = info.default_system_prompt
                }
            }

            // ---- MCP servers (extra tools) ----
            ScrollView {
                id: tabScroll6
                clip: true
                contentWidth: availableWidth
                ColumnLayout {
                    width: tabScroll6.availableWidth
                    spacing: 4
                    Hint {
                        text: "MCP servers give Friday more tools. Give each a name and the command that starts it "
                              + "(for example: npx -y @modelcontextprotocol/server-filesystem ~/Documents) or its URL. "
                              + "Environment variables and headers can be added in config.toml."
                    }
                    Repeater {
                        id: mcpRepeater
                        objectName: "mcpRepeater"
                        model: root.mcpList
                        delegate: Rectangle {
                            required property var modelData
                            required property int index
                            Layout.fillWidth: true
                            Layout.topMargin: 8
                            implicitHeight: mcpColumn.implicitHeight + 20
                            radius: 8
                            color: "#0d1b30"
                            border.width: 1
                            border.color: "#2a4466"
                            ColumnLayout {
                                id: mcpColumn
                                anchors.fill: parent
                                anchors.margins: 10
                                spacing: 4
                                RowLayout {
                                    Layout.fillWidth: true
                                    Field {
                                        Layout.fillWidth: false
                                        Layout.preferredWidth: 150
                                        placeholderText: "name"
                                        text: modelData.name
                                        onTextEdited: root.mcpList[index].name = text
                                    }
                                    Switch {
                                        text: "Friday may use it"
                                        checked: modelData.enabled
                                        onToggled: root.mcpList[index].enabled = checked
                                    }
                                    Item { Layout.fillWidth: true }
                                    Button {
                                        text: "Remove"
                                        flat: true
                                        onClicked: {
                                            var list = root.mcpList.slice()
                                            list.splice(index, 1)
                                            root.mcpList = list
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
                                    Label { text: "Ask first:"; color: "#8fb4dd"; font.pixelSize: 12 }
                                    ComboBox {
                                        Layout.fillWidth: true
                                        model: ["Before tools that could change or delete things", "Before every tool"]
                                        currentIndex: modelData.confirm === "always" ? 1 : 0
                                        onActivated: root.mcpList[index].confirm = currentIndex === 1 ? "always" : "destructive"
                                    }
                                }
                                Label {
                                    Layout.fillWidth: true
                                    wrapMode: Text.WordWrap
                                    font.pixelSize: 11
                                    property var live: root.mcpLive[modelData.name] || {}
                                    color: live.status === "error" ? "#ff8a8a" : live.status === "connected" ? "#7dff9b" : "#5f7fa3"
                                    text: !modelData.name ? "New server: save to start it."
                                          : live.status === "connected" ? "Connected, " + live.tools + " tools."
                                          : live.status === "error" ? "Not working: " + live.error
                                          : live.status === "off" ? "Off."
                                          : live.status === "starting" ? "Starting..."
                                          : "Save to start it."
                                }
                            }
                        }
                    }
                    Button {
                        objectName: "addMcpButton"
                        text: "Add server"
                        Layout.topMargin: 8
                        onClicked: root.mcpList = root.mcpList.concat([{ name: "", target: "", enabled: true, confirm: "destructive" }])
                    }
                    Hint {
                        text: "Tools a server marks as read-only (or as never deleting anything) run straight away; "
                              + "anything else asks you first. Only add servers you trust: they run on your computer."
                    }
                    Item { Layout.fillHeight: true }
                }
            }
        }

        Label {
            id: status
            objectName: "status"
            Layout.fillWidth: true
            wrapMode: Text.WordWrap
            font.pixelSize: 13
        }

        RowLayout {
            Layout.fillWidth: true
            spacing: 10
            Button {
                text: "Open config folder"
                flat: true
                onClicked: bridge.openConfigFolder()
            }
            Item { Layout.fillWidth: true }
            Button {
                text: "Close"
                onClicked: root.close()
            }
            Button {
                id: saveButton
                objectName: "saveButton"
                text: "Save"
                contentItem: Text {
                    text: saveButton.text
                    color: "#ffffff"
                    horizontalAlignment: Text.AlignHCenter
                    verticalAlignment: Text.AlignVCenter
                }
                background: Rectangle {
                    implicitWidth: 100
                    implicitHeight: 40
                    color: saveButton.down ? "#2559a8" : "#2f6fd0"
                }
                onClicked: {
                    var values = {
                        provider: providerBox.currentText,
                        model: modelBox.editText,
                        vision_model: visionBox.editText,
                        api_key: keyField.text,
                        max_tool_rounds: roundsBox.value,
                        shell_confirm: ["risky", "changes", "always"][shellBox.currentIndex],
                        computer_enabled: computerSwitch.checked,
                        computer_confirm: computerBox.currentIndex === 1 ? "always" : "risky",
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
                        text_bar_hotkey: barKeyField.text,
                        stop_hotkey: stopKeyField.text,
                        system_prompt: promptArea.text
                    }
                    var r = bridge.saveSettings(values)
                    status.color = r.ok ? "#7dff9b" : "#ff8a8a"
                    status.text = r.message
                    if (r.ok) {
                        var keepMessage = r.message
                        reload()           // refresh "key saved" and installed voices
                        status.color = "#7dff9b"
                        status.text = keepMessage
                    }
                }
            }
        }

        Label {
            objectName: "updateLink"
            Layout.fillWidth: true
            visible: !!(info.update && info.update.version)
            text: visible ? "Friday " + info.update.version + " is available: <a href=\"" + info.update.url
                            + "\" style=\"color:#7db8ff\">download it</a>" : ""
            textFormat: Text.RichText
            color: "#8fb4dd"
            font.pixelSize: 12
            onLinkActivated: function (link) { Qt.openUrlExternally(link) }
            MouseArea { anchors.fill: parent; acceptedButtons: Qt.NoButton; cursorShape: parent.hoveredLink ? Qt.PointingHandCursor : Qt.ArrowCursor }
        }

        Label {
            Layout.fillWidth: true
            text: bridge.about + "\nConfig: " + (info.config_file || "") + "\nData: " + (info.data_dir || "")
            color: "#5f7fa3"
            font.pixelSize: 10
            wrapMode: Text.WrapAnywhere
        }
    }
}
