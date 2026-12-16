// The AirDrop icon: blue disc with white concentric arcs and a dot, optionally pulsing.
import QtQuick

Item {
    id: g
    property bool pulsing: false
    Repeater {
        model: g.pulsing ? 2 : 0
        Rectangle {
            required property int index
            anchors.centerIn: parent; width: g.width; height: width; radius: width / 2
            color: "transparent"; border.width: 2; border.color: "#0A84FF"
            opacity: 0
            SequentialAnimation on scale {
                loops: Animation.Infinite
                PauseAnimation { duration: index * 900 }
                NumberAnimation { from: 1; to: 1.9; duration: 1800; easing.type: Easing.OutCubic }
            }
            SequentialAnimation on opacity {
                loops: Animation.Infinite
                PauseAnimation { duration: index * 900 }
                NumberAnimation { from: 0.7; to: 0; duration: 1800; easing.type: Easing.OutCubic }
            }
        }
    }
    Rectangle {
        anchors.fill: parent; radius: width / 2
        gradient: Gradient {
            GradientStop { position: 0; color: "#5AC8FA" }
            GradientStop { position: 1; color: "#0A64D8" }
        }
    }
    Canvas {
        anchors.fill: parent
        onPaint: {
            var c = getContext("2d"); c.reset();
            var w = width, cx = w / 2, cy = w * 0.62;
            c.strokeStyle = "white"; c.lineCap = "round"; c.lineWidth = w * 0.055;
            [0.14, 0.25, 0.36].forEach(function (r) {
                c.beginPath(); c.arc(cx, cy, w * r, Math.PI * 1.18, Math.PI * 1.82); c.stroke();
            });
            c.fillStyle = "white";
            c.beginPath(); c.moveTo(cx, cy - w * 0.02); c.lineTo(cx + w * 0.075, cy + w * 0.12); c.lineTo(cx - w * 0.075, cy + w * 0.12); c.closePath(); c.fill();
        }
    }
}
