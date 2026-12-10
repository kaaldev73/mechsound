import QtQuick
import Quickshell
import Quickshell.Io
import qs.Ui

BarWidget {
  id: root
  moduleName: "io.github.kaaldev73.mechsound"

  property bool enabled: true
  property bool running: false
  property string keyboardPack: ""
  property int volume: 0
  readonly property string cli: Qt.resolvedUrl("bin/mechsound").toString().replace("file://", "")

  implicitWidth: button.implicitWidth
  implicitHeight: button.implicitHeight

  function refresh() {
    if (!statusProc.running) statusProc.running = true
  }

  // Run a mechsound subcommand, then re-read state so the icon updates at once.
  function mech(args) {
    cmdProc.command = ["python3", root.cli].concat(args)
    cmdProc.running = true
  }

  Process {
    id: statusProc
    command: ["python3", root.cli, "status", "--json"]
    stdout: StdioCollector {
      onStreamFinished: {
        try {
          var s = JSON.parse(text)
          root.enabled = s.enabled
          root.running = s.running
          root.keyboardPack = s.keyboard_pack
          root.volume = s.volume
        } catch (e) {}
      }
    }
  }

  Process {
    id: cmdProc
    onExited: root.refresh()
  }

  Timer {
    interval: 3000
    running: true
    repeat: true
    triggeredOnStart: true
    onTriggered: root.refresh()
  }

  BarIconButton {
    id: button
    anchors.fill: parent
    bar: root.bar
    text: ""
    active: root.enabled && root.running
    tooltipText: !root.running ? "Mechsound daemon is not running"
               : root.enabled ? "Mechsound on: " + root.keyboardPack + " (" + root.volume + "%)"
               : "Mechsound muted"
    onPressed: function(b) {
      if (b === Qt.RightButton) root.mech(["pack", "next"])
      else if (b === Qt.MiddleButton) root.mech(["pack", "next", "--mouse"])
      else root.mech(["toggle"])
    }
    onWheelMoved: function(delta) {
      root.mech(["volume", delta > 0 ? "+5" : "-5"])
    }
  }
}
