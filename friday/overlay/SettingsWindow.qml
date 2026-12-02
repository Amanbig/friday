import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

ApplicationWindow {
    id: root
    title: "Friday Settings"
    width: 480
    height: 600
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

    property var info: ({ providers: {}, provider_names: [] })

    function open() {
        reload()
        show()
        raise()
        requestActivate()
    }

    function reload() {
        info = bridge.settingsState()
        providerBox.model = info.provider_names
        providerBox.currentIndex = Math.max(0, info.provider_names.indexOf(info.provider))
        fill(providerBox.currentText)
        hotkeyField.text = info.hotkey
        status.text = ""
    }

    // Show the saved values for one provider.
    function fill(name) {
        var p = info.providers[name]
        if (!p) return
        modelField.text = p.model
        visionField.text = p.vision_model
        keyField.text = ""
        keyLabel.text = p.api_key_env !== "" ? "API key  (" + p.api_key_env + ")" : "API key"
        keyField.enabled = p.api_key_env !== ""
        keyField.placeholderText = p.api_key_env === "" ? "Not needed for this provider"
            : (p.has_key ? "Saved. Leave blank to keep it." : "Paste your API key")
    }

    component FieldLabel: Label {
        color: "#8fb4dd"
        font.pixelSize: 12
        Layout.topMargin: 6
    }

    component Field: TextField {
        Layout.fillWidth: true
        color: "#d8ecff"
        selectionColor: "#1d4f91"
        placeholderTextColor: "#6f8fb0"
        font.family: "monospace"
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
        anchors.margins: 24
        spacing: 4

        Label {
            text: "Settings"
            color: "#d8ecff"
            font.pixelSize: 20
            font.letterSpacing: 2
        }

        FieldLabel { text: "Language model provider" }
        ComboBox {
            id: providerBox
            Layout.fillWidth: true
            onActivated: root.fill(currentText)
        }

        FieldLabel { text: "Model" }
        Field { id: modelField; objectName: "modelField" }

        FieldLabel { text: "Vision model (reads your screen; leave empty to turn this off)" }
        Field { id: visionField; objectName: "visionField" }

        FieldLabel { id: keyLabel; text: "API key" }
        Field {
            id: keyField
            objectName: "keyField"
            echoMode: TextInput.Password
        }

        FieldLabel { text: "Stop hotkey  (example: <ctrl>+<shift>+<f12>)" }
        Field { id: hotkeyField; objectName: "hotkeyField" }

        Label {
            id: status
            objectName: "status"
            Layout.fillWidth: true
            Layout.topMargin: 10
            wrapMode: Text.WordWrap
            font.pixelSize: 13
        }

        Item { Layout.fillHeight: true }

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
                    var r = bridge.saveSettings(providerBox.currentText, modelField.text,
                                                visionField.text, keyField.text, hotkeyField.text)
                    status.color = r.ok ? "#7dff9b" : "#ff8a8a"
                    status.text = r.message
                    if (r.ok) {
                        info = bridge.settingsState()   // refresh "key saved" state
                        fill(providerBox.currentText)
                    }
                }
            }
        }

        Label {
            Layout.fillWidth: true
            text: "Config: " + (info.config_file || "") + "\nData: " + (info.data_dir || "")
            color: "#5f7fa3"
            font.pixelSize: 10
            wrapMode: Text.WrapAnywhere
        }
    }
}
