//@ pragma Env QT_QUICK_CONTROLS_STYLE=Basic

// Niri-style overview for shell-hub's Niri features (Super+Tab), in every shell on Hyprland.
// Every monitor shows its own workspace grid zoomed out, with live windows.
//   niri-overview.sh start | toggle | open | close   (beside this folder; Super+Tab)
//   which runs qs -p <this folder> and qs ipc -p <this folder> call overview …
// Esc, Super+Tab or a click on the backdrop closes it. Only workspaces that
// exist are shown. Click a workspace or a window to go there, middle-click a
// window to close it, drag a window onto another workspace on any monitor (or onto a "+"
// slot that appears beside each row and under the last one while dragging)
// to move it, arrows + Enter to pick with the keyboard.

import QtQuick
import Quickshell
import Quickshell.Io
import Quickshell.Wayland
import Quickshell.Hyprland
import "services"

ShellRoot {
    Variants {
        model: Quickshell.screens

        PanelWindow {
            id: panel
            required property var modelData
            readonly property string monitorName: Hyprland.monitorFor(modelData)?.name ?? modelData.name

            screen: modelData
            visible: Data.open
            color: "transparent"
            anchors {
                top: true
                bottom: true
                left: true
                right: true
            }
            exclusionMode: ExclusionMode.Ignore
            WlrLayershell.layer: WlrLayer.Overlay
            WlrLayershell.namespace: "quickshell:niri-overview"
            WlrLayershell.keyboardFocus: (Data.open && Data.keyboardMonitor === monitorName) ? WlrKeyboardFocus.Exclusive : WlrKeyboardFocus.None

            MonitorGrid {
                anchors.fill: parent
                monitorName: panel.monitorName
                hasKeyboard: Data.keyboardMonitor === panel.monitorName
            }
        }
    }

    IpcHandler {
        target: "overview"

        function toggle(): void {
            Data.toggle();
        }
        function open(): void {
            if (!Data.open)
                Data.show();
        }
        function close(): void {
            Data.close(null);
        }
        // overview.close_window_keys (Super+W): close the window under the cursor.
        function closeHovered(): void {
            Data.closeHovered();
        }
        // niri-overview.sh: is it running?
        function ping(): string {
            return "ok";
        }
    }
}
