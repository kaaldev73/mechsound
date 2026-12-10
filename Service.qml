import QtQuick
import Quickshell
import Quickshell.Io

// Headless service: keeps the mechsound daemon running for as long as the shell is.
Item {
    id: root
    property var shell: null
    property bool stopping: false

    readonly property string cli: Qt.resolvedUrl("bin/mechsound").toString().replace("file://", "")

    // Exit codes from backend_linux.py that mean "retrying will not help".
    readonly property var fatal: ({
        3: "Missing packages. Run: omarchy pkg add python-evdev python-numpy python-sounddevice python-soundfile",
        4: "Cannot read key presses. Run: sudo usermod -aG input $USER, then log out and back in."
    })

    function start() {
        if (root.stopping || daemon.running) return
        daemon.running = true
    }

    Process {
        id: daemon
        command: ["python3", root.cli, "daemon", "--die-with-parent"]
        stderr: StdioCollector {
            onStreamFinished: if (text.trim() !== "") console.warn("mechsound: " + text.trim())
        }
        onExited: function(exitCode, exitStatus) {
            if (root.stopping) return
            if (root.fatal[exitCode] !== undefined) {
                notifier.command = ["notify-send", "-u", "normal", "Mechsound", root.fatal[exitCode]]
                notifier.running = true
                return
            }
            restart.start()  // crashed, or another instance holds the lock: try again shortly
        }
    }

    Process { id: notifier }

    Timer {
        id: restart
        interval: 5000
        onTriggered: root.start()
    }

    Component.onCompleted: start()
    Component.onDestruction: {
        root.stopping = true
        restart.stop()
        daemon.running = false
    }
}
