import QtQuick
import QtQuick.Shapes

// The animated "arc reactor" at the centre of the HUD.
// Inputs: accent colour, assistant state ("idle" | "listening" | "thinking" | "speaking"), audio level 0..1.
Item {
    id: root
    width: 320
    height: 320

    property color accent: "#3a8dff"
    property string state: "idle"
    property real level: 0

    readonly property real cx: width / 2
    readonly property real cy: height / 2
    readonly property bool active: state !== "idle"

    // Spin speed depends on what Friday is doing, and eases between states.
    readonly property real targetSpeed: state === "thinking" ? 3.4 : (state === "idle" ? 0.45 : 1.3)
    property real speed: targetSpeed
    Behavior on speed { NumberAnimation { duration: 700; easing.type: Easing.InOutQuad } }

    property real angleA: 0      // tick dial
    property real angleB: 0      // segmented ring
    property real angleC: 0      // inner arcs
    property real phase: 0       // drives breathing and the waveform

    // Idle needs far fewer frames than an active state; paused completely when hidden.
    Timer {
        interval: root.active ? 33 : 50
        running: root.visible
        repeat: true
        onTriggered: {
            var dt = interval / 1000
            root.angleA = (root.angleA + 2.0 * dt * root.speed) % 360
            root.angleB = (root.angleB - 14.0 * dt * root.speed + 360) % 360
            root.angleC = (root.angleC + 24.0 * dt * root.speed) % 360
            root.phase += dt * (1.2 + root.speed)
            wave.requestPaint()
        }
    }

    function withAlpha(c, a) { return Qt.rgba(c.r, c.g, c.b, a) }

    // ---- soft glow behind everything --------------------------------------
    Shape {
        anchors.fill: parent
        ShapePath {
            strokeWidth: -1
            fillGradient: RadialGradient {
                centerX: root.cx; centerY: root.cy; centerRadius: 158
                focalX: root.cx; focalY: root.cy
                GradientStop { position: 0.0; color: root.withAlpha(root.accent, 0.30 + root.level * 0.35) }
                GradientStop { position: 0.45; color: root.withAlpha(root.accent, 0.10 + root.level * 0.10) }
                GradientStop { position: 1.0; color: root.withAlpha(root.accent, 0.0) }
            }
            PathAngleArc { centerX: root.cx; centerY: root.cy; radiusX: 158; radiusY: 158; startAngle: 0; sweepAngle: 360 }
        }
    }

    // ---- fixed thin rings ----------------------------------------------------
    Shape {
        anchors.fill: parent
        ShapePath {
            strokeWidth: 1
            strokeColor: root.withAlpha(root.accent, 0.35)
            fillColor: "transparent"
            PathAngleArc { centerX: root.cx; centerY: root.cy; radiusX: 152; radiusY: 152; startAngle: 0; sweepAngle: 360 }
        }
        ShapePath {
            strokeWidth: 1
            strokeColor: root.withAlpha(root.accent, 0.30)
            fillColor: "transparent"
            strokeStyle: ShapePath.DashLine
            dashPattern: [2, 7]
            PathAngleArc { centerX: root.cx; centerY: root.cy; radiusX: 112; radiusY: 112; startAngle: 0; sweepAngle: 360 }
        }
        ShapePath {
            strokeWidth: 1
            strokeColor: root.withAlpha(root.accent, 0.45)
            fillColor: "transparent"
            PathAngleArc { centerX: root.cx; centerY: root.cy; radiusX: 56; radiusY: 56; startAngle: 0; sweepAngle: 360 }
        }
    }

    // ---- tick dial (slow) ----------------------------------------------------
    Item {
        x: root.cx; y: root.cy
        rotation: root.angleA
        Repeater {
            model: 72
            Item {
                rotation: index * 5
                Rectangle {
                    x: -0.5
                    y: -150
                    width: index % 6 === 0 ? 2 : 1
                    height: index % 6 === 0 ? 11 : 5
                    color: root.accent
                    opacity: index % 6 === 0 ? 0.95 : 0.45
                }
            }
        }
    }

    // ---- segmented ring (counter-rotates; fastest while thinking) -----------
    Item {
        x: root.cx; y: root.cy
        rotation: root.angleB
        Shape {
            x: -root.cx; y: -root.cy
            width: root.width; height: root.height
            ShapePath {
                strokeWidth: 4
                strokeColor: root.accent
                fillColor: "transparent"
                capStyle: ShapePath.RoundCap
                PathAngleArc { centerX: root.cx; centerY: root.cy; radiusX: 132; radiusY: 132; startAngle: 10; sweepAngle: 78 }
                PathAngleArc { centerX: root.cx; centerY: root.cy; radiusX: 132; radiusY: 132; startAngle: 130; sweepAngle: 78 }
                PathAngleArc { centerX: root.cx; centerY: root.cy; radiusX: 132; radiusY: 132; startAngle: 250; sweepAngle: 78 }
            }
            ShapePath {
                strokeWidth: 1.5
                strokeColor: root.withAlpha(root.accent, 0.7)
                fillColor: "transparent"
                capStyle: ShapePath.RoundCap
                PathAngleArc { centerX: root.cx; centerY: root.cy; radiusX: 124; radiusY: 124; startAngle: 95; sweepAngle: 25 }
                PathAngleArc { centerX: root.cx; centerY: root.cy; radiusX: 124; radiusY: 124; startAngle: 215; sweepAngle: 25 }
                PathAngleArc { centerX: root.cx; centerY: root.cy; radiusX: 124; radiusY: 124; startAngle: 335; sweepAngle: 25 }
            }
        }
    }

    // ---- audio-reactive bars ---------------------------------------------------
    Canvas {
        id: wave
        anchors.fill: parent
        onPaint: {
            var c = getContext("2d")
            c.reset()
            c.translate(width / 2, height / 2)
            c.lineCap = "round"
            c.strokeStyle = root.accent
            var n = 64
            for (var i = 0; i < n; i++) {
                var a = i * 2 * Math.PI / n
                var wobble = Math.abs(Math.sin(root.phase * 2.1 + i * 0.55) * Math.cos(root.phase * 1.3 + i * 0.21))
                var len = root.active ? 3 + (4 + root.level * 34) * (0.25 + 0.75 * wobble) : 3 + 1.5 * wobble
                c.globalAlpha = root.active ? 0.9 : 0.5
                c.lineWidth = 2.4
                c.beginPath()
                c.moveTo(Math.cos(a) * 88, Math.sin(a) * 88)
                c.lineTo(Math.cos(a) * (88 + len), Math.sin(a) * (88 + len))
                c.stroke()
            }
        }
    }

    // ---- inner arcs (counter-rotating) -----------------------------------------
    Item {
        x: root.cx; y: root.cy
        rotation: root.angleC
        Shape {
            x: -root.cx; y: -root.cy
            width: root.width; height: root.height
            ShapePath {
                strokeWidth: 2.5
                strokeColor: root.withAlpha(root.accent, 0.9)
                fillColor: "transparent"
                capStyle: ShapePath.RoundCap
                PathAngleArc { centerX: root.cx; centerY: root.cy; radiusX: 66; radiusY: 66; startAngle: 20; sweepAngle: 65 }
                PathAngleArc { centerX: root.cx; centerY: root.cy; radiusX: 66; radiusY: 66; startAngle: 200; sweepAngle: 65 }
            }
        }
    }

    // ---- core: breathes when idle, swells with the audio level -------------------
    Item {
        id: core
        x: root.cx; y: root.cy
        property real size: 62 * (0.92 + 0.06 * Math.sin(root.phase * 0.9) + root.level * 0.38)
        Behavior on size { NumberAnimation { duration: 90 } }

        Shape {
            x: -root.cx; y: -root.cy
            width: root.width; height: root.height
            ShapePath {
                strokeWidth: 2
                strokeColor: root.accent
                fillGradient: RadialGradient {
                    centerX: root.cx; centerY: root.cy; centerRadius: Math.max(1, core.size / 2)
                    focalX: root.cx; focalY: root.cy
                    GradientStop { position: 0.0; color: Qt.rgba(1, 1, 1, 0.95) }
                    GradientStop { position: 0.5; color: root.withAlpha(root.accent, 0.85) }
                    GradientStop { position: 1.0; color: root.withAlpha(root.accent, 0.25) }
                }
                PathAngleArc {
                    centerX: root.cx; centerY: root.cy
                    radiusX: core.size / 2; radiusY: core.size / 2
                    startAngle: 0; sweepAngle: 360
                }
            }
        }
    }
}
