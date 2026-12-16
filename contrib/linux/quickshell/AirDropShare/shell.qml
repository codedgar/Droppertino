// macOS-style AirDrop share sheet. Launched by ~/.local/bin/airdrop-share with
// AIRDROP_SHARE_FILES (JSON array of absolute paths). The backend
// (~/.local/share/airdrop/airdrop_share.py) finds Apple devices over AWDL and sends.
import QtQuick
import QtQuick.Effects
import Quickshell
import Quickshell.Io
import Quickshell.Wayland

ShellRoot {
    id: root
    readonly property var files: JSON.parse(Quickshell.env("AIRDROP_SHARE_FILES") || "[]")
    readonly property string fam: "Open Runde"
    readonly property bool dark: true
    readonly property color fg: dark ? "white" : "#1D1D1F"
    readonly property color fg2: dark ? Qt.rgba(1, 1, 1, 0.55) : Qt.rgba(0, 0, 0, 0.5)
    readonly property color accent: "#0A84FF"
    property bool closing: false

    function baseName(p) { return p.split("/").pop(); }
    function isImage(p) { return /\.(png|jpe?g|gif|webp|heic|bmp|svg)$/i.test(p); }
    function ext(p) { var m = /\.([^.\/]+)$/.exec(p); return m ? m[1].toUpperCase() : "FILE"; }
    // the backend reports which items are folders (QML has no stat)
    property var dirs: ({})
    function isDir(p) { return dirs[p] === true; }
    function kindText(p) { return isDir(p) ? "Folder" : ext(p) + " file"; }
    function quit() { if (closing) return; closing = true; backend.write("quit\n"); quitTimer.start(); }

    ListModel { id: devices }  // id, name, state

    function indexOf(id) { for (var i = 0; i < devices.count; i++) if (devices.get(i).id === id) return i; return -1; }

    Process {
        id: backend
        running: root.files.length > 0
        stdinEnabled: true
        // DROPPERTINO_PYTHON: a Python that can import droppertino (e.g. its venv); set in airdrop.conf
        command: [Quickshell.env("DROPPERTINO_PYTHON") || "python3", "-I",
                  Quickshell.env("HOME") + "/.local/share/airdrop/airdrop_share.py"].concat(root.files)
        environment: ({ OPENSSL_CONF: Quickshell.env("HOME") + "/.config/airdrop/openssl-airdrop.cnf" })
        stdout: SplitParser {
            onRead: line => {
                var ev; try { ev = JSON.parse(line); } catch (e) { return; }
                if (ev.event === "items") { var d = {}; ev.dirs.forEach(function (p) { d[p] = true; }); root.dirs = d; return; }
                if (ev.event === "status") console.log("airdrop:", ev.id, ev.state, ev.detail || "");
                var i = root.indexOf(ev.id);
                if (ev.event === "device" && i < 0) devices.append({ id: ev.id, name: ev.name, state: "" });
                else if (ev.event === "gone" && i >= 0 && devices.get(i).state === "") devices.remove(i);
                else if (ev.event === "status" && i >= 0) devices.setProperty(i, "state", ev.state);
            }
        }
        stderr: SplitParser { onRead: line => console.log("backend:", line) }
        onExited: if (!root.closing) Qt.quit()
    }
    Timer { id: quitTimer; interval: 400; onTriggered: Qt.quit() }

    PanelWindow {
        id: win
        implicitWidth: 560; implicitHeight: 330
        color: "transparent"
        exclusionMode: ExclusionMode.Ignore
        WlrLayershell.layer: WlrLayer.Overlay
        WlrLayershell.namespace: "airdrop-share"
        WlrLayershell.keyboardFocus: WlrKeyboardFocus.Exclusive

        Rectangle {
            id: card
            anchors.fill: parent; anchors.margins: 16
            radius: 22
            color: root.dark ? Qt.rgba(0.16, 0.16, 0.17, 0.97) : Qt.rgba(0.97, 0.97, 0.98, 0.97)
            border.width: 1; border.color: root.dark ? Qt.rgba(1, 1, 1, 0.13) : Qt.rgba(0, 0, 0, 0.1)
            layer.enabled: true
            layer.effect: MultiEffect { shadowEnabled: true; shadowBlur: 0.9; shadowOpacity: 0.45; shadowVerticalOffset: 8 }
            opacity: root.closing ? 0 : 1; scale: root.closing ? 0.96 : 1
            Component.onCompleted: { opacity = 1; }
            Behavior on opacity { NumberAnimation { duration: 180; easing.type: Easing.OutCubic } }
            Behavior on scale { NumberAnimation { duration: 180; easing.type: Easing.OutCubic } }

            focus: true
            Keys.onEscapePressed: root.quit()

            // header: what's being shared
            Row {
                id: header
                x: 22; y: 20; spacing: 14
                Item {
                    width: 46; height: 46
                    Image {
                        anchors.fill: parent; visible: root.files.length > 0 && root.isImage(root.files[0])
                        source: visible ? "file://" + root.files[0] : ""; fillMode: Image.PreserveAspectCrop
                        sourceSize: Qt.size(92, 92); asynchronous: true
                        layer.enabled: true
                        layer.effect: MultiEffect { maskEnabled: true; maskSource: thumbMask }
                    }
                    Rectangle { id: thumbMask; anchors.fill: parent; radius: 8; visible: false; layer.enabled: true }
                    Canvas {  // macOS-style blue folder
                        id: folderGlyph
                        anchors.fill: parent
                        visible: root.files.length > 0 && root.isDir(root.files[0])
                        onVisibleChanged: requestPaint()
                        onPaint: {
                            var c = getContext("2d"); c.reset();
                            function rr(x, y, w, h, r) { c.beginPath(); c.moveTo(x + r, y); c.arcTo(x + w, y, x + w, y + h, r); c.arcTo(x + w, y + h, x, y + h, r); c.arcTo(x, y + h, x, y, r); c.arcTo(x, y, x + w, y, r); c.closePath(); }
                            c.fillStyle = "#3A8EE6"; rr(3, 8, 18, 10, 3); c.fill();
                            var g = c.createLinearGradient(0, 12, 0, 42); g.addColorStop(0, "#6CB8FF"); g.addColorStop(1, "#3A8EE6");
                            c.fillStyle = g; rr(3, 12, 40, 29, 4); c.fill();
                        }
                    }
                    Rectangle {  // document glyph for other files
                        visible: !(root.files.length > 0 && (root.isImage(root.files[0]) || root.isDir(root.files[0])))
                        anchors.centerIn: parent; width: 36; height: 46; radius: 4
                        color: "#F2F2F7"; border.color: Qt.rgba(0, 0, 0, 0.15)
                        Text { anchors.centerIn: parent; anchors.verticalCenterOffset: 8; text: root.files.length ? root.ext(root.files[0]).slice(0, 4) : ""
                               font.family: root.fam; font.pixelSize: 9; font.weight: Font.Bold; color: "#636366" }
                    }
                }
                Column {
                    anchors.verticalCenter: parent.verticalCenter; spacing: 2
                    Text { width: 360; elide: Text.ElideMiddle; color: root.fg; font.family: root.fam; font.pixelSize: 14; font.weight: Font.DemiBold
                           text: root.files.length === 1 ? root.baseName(root.files[0]) : root.files.length + " items" }
                    Text { color: root.fg2; font.family: root.fam; font.pixelSize: 12
                           text: root.files.length === 1 ? root.kindText(root.files[0]) : root.files.map(root.baseName).join(", ")
                           width: 360; elide: Text.ElideRight }
                }
            }
            Rectangle { x: 0; y: 84; width: parent.width; height: 1; color: root.dark ? Qt.rgba(1, 1, 1, 0.08) : Qt.rgba(0, 0, 0, 0.08) }

            Text { x: 22; y: 98; text: "AirDrop"; color: root.fg2; font.family: root.fam; font.pixelSize: 12; font.weight: Font.DemiBold }

            // empty state: radiating AirDrop glyph
            Column {
                visible: devices.count === 0
                anchors.horizontalCenter: parent.horizontalCenter; y: 124; spacing: 10
                AirDropGlyph { anchors.horizontalCenter: parent.horizontalCenter; width: 64; height: 64; pulsing: true }
                Text { anchors.horizontalCenter: parent.horizontalCenter; text: "Looking for people…"; color: root.fg2; font.family: root.fam; font.pixelSize: 13 }
                Text { anchors.horizontalCenter: parent.horizontalCenter; width: 420; horizontalAlignment: Text.AlignHCenter; wrapMode: Text.WordWrap
                       text: "The other device needs AirDrop set to Everyone, or open its AirDrop window."; color: root.fg2; opacity: 0.8
                       font.family: root.fam; font.pixelSize: 11 }
            }

            ListView {
                id: list
                visible: devices.count > 0
                x: 14; y: 122; width: parent.width - 28; height: 120
                orientation: ListView.Horizontal; spacing: 6; clip: true
                model: devices
                add: Transition { NumberAnimation { property: "opacity"; from: 0; to: 1; duration: 220 } NumberAnimation { property: "scale"; from: 0.8; to: 1; duration: 260; easing.type: Easing.OutBack } }
                delegate: Item {
                    id: dev
                    required property string id
                    required property string name
                    required property string state
                    width: 96; height: 120
                    readonly property bool busy: state === "waiting" || state === "sending"
                    Rectangle {  // hover/press highlight
                        anchors.horizontalCenter: parent.horizontalCenter; y: 0; width: 84; height: 84; radius: 16
                        color: root.dark ? Qt.rgba(1, 1, 1, ma.pressed ? 0.14 : 0.07) : Qt.rgba(0, 0, 0, ma.pressed ? 0.1 : 0.05)
                        visible: ma.containsMouse && !dev.busy
                    }
                    Rectangle {  // avatar
                        id: avatar
                        anchors.horizontalCenter: parent.horizontalCenter; y: 10; width: 64; height: 64; radius: 32
                        gradient: Gradient {
                            GradientStop { position: 0; color: "#A1A1A6" }
                            GradientStop { position: 1; color: "#6C6C70" }
                        }
                        Canvas {  // device glyph, like macOS shows for nearby devices without a contact photo
                            anchors.fill: parent
                            readonly property string kind: /iphone|phone/i.test(dev.name) ? "phone" : (/ipad/i.test(dev.name) ? "tablet" : (/imac|mac ?mini|mac ?studio|mac ?pro\b(?! *book)/i.test(dev.name) && !/book/i.test(dev.name) ? "desktop" : "laptop"))
                            onPaint: {
                                var c = getContext("2d"); c.reset();
                                c.fillStyle = "white"; c.strokeStyle = "white"; c.lineWidth = 2.2; c.lineJoin = "round";
                                function rr(x, y, w, h, r) { c.beginPath(); c.moveTo(x + r, y); c.arcTo(x + w, y, x + w, y + h, r); c.arcTo(x + w, y + h, x, y + h, r); c.arcTo(x, y + h, x, y, r); c.arcTo(x, y, x + w, y, r); c.closePath(); }
                                if (kind === "phone") { rr(24, 15, 16, 34, 4); c.stroke(); c.fillRect(29, 18, 6, 1.6); }
                                else if (kind === "tablet") { rr(19, 16, 26, 33, 3.5); c.stroke(); }
                                else if (kind === "desktop") { rr(15, 17, 34, 23, 2.5); c.stroke(); c.fillRect(29, 40, 6, 6); c.fillRect(24, 46, 16, 2.2); }
                                else { rr(18, 19, 28, 19, 2.5); c.stroke(); rr(13, 39.5, 38, 3.2, 1.6); c.fill(); }
                            }
                        }
                        Rectangle {  // done badge
                            visible: dev.state === "done"
                            anchors.right: parent.right; anchors.bottom: parent.bottom; width: 22; height: 22; radius: 11
                            color: "#30D158"; border.width: 2; border.color: card.color
                            Text { anchors.centerIn: parent; text: "✓"; color: "white"; font.pixelSize: 13; font.weight: Font.Bold }
                        }
                    }
                    Canvas {  // progress ring
                        id: ring
                        anchors.centerIn: avatar; width: 74; height: 74
                        visible: dev.busy
                        property real angle: 0
                        NumberAnimation on angle { from: 0; to: 360; duration: 1100; loops: Animation.Infinite; running: ring.visible }
                        onAngleChanged: requestPaint()
                        onPaint: {
                            var c = getContext("2d"); c.reset();
                            c.lineWidth = 3; c.lineCap = "round";
                            c.strokeStyle = Qt.rgba(1, 1, 1, 0.12); c.beginPath(); c.arc(37, 37, 35, 0, Math.PI * 2); c.stroke();
                            c.strokeStyle = root.accent; c.beginPath();
                            var a = angle * Math.PI / 180 - Math.PI / 2;
                            c.arc(37, 37, 35, a, a + (dev.state === "sending" ? Math.PI * 1.2 : Math.PI * 0.5)); c.stroke();
                        }
                    }
                    Text {
                        id: nameText
                        anchors.horizontalCenter: parent.horizontalCenter; y: 80; width: 92
                        horizontalAlignment: Text.AlignHCenter; elide: Text.ElideRight; maximumLineCount: 2; wrapMode: Text.WordWrap
                        text: dev.name; color: root.fg; font.family: root.fam; font.pixelSize: 12
                    }
                    Text {
                        anchors.horizontalCenter: parent.horizontalCenter; anchors.top: nameText.bottom; anchors.topMargin: 1
                        text: ({ waiting: "Waiting…", sending: "Sending…", done: "Sent", declined: "Declined", failed: "Failed" })[dev.state] || ""
                        color: dev.state === "declined" || dev.state === "failed" ? "#FF453A" : (dev.state === "done" ? "#30D158" : root.fg2)
                        font.family: root.fam; font.pixelSize: 11
                    }
                    MouseArea {
                        id: ma; anchors.fill: parent; hoverEnabled: true
                        cursorShape: dev.busy ? Qt.ArrowCursor : Qt.PointingHandCursor
                        onClicked: if (!dev.busy) { devices.setProperty(root.indexOf(dev.id), "state", "waiting"); backend.write("send " + dev.id + "\n"); }
                    }
                }
            }

            // Done button
            Rectangle {
                anchors.right: parent.right; anchors.bottom: parent.bottom; anchors.margins: 16
                width: 76; height: 28; radius: 7
                color: doneMa.pressed ? Qt.darker(root.accent, 1.2) : root.accent
                Text { anchors.centerIn: parent; text: "Done"; color: "white"; font.family: root.fam; font.pixelSize: 13; font.weight: Font.DemiBold }
                MouseArea { id: doneMa; anchors.fill: parent; cursorShape: Qt.PointingHandCursor; onClicked: root.quit() }
            }
        }
    }
}
