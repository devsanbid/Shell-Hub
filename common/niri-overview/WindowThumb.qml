pragma ComponentBehavior: Bound

// A live window in the overview. Click: focus it. Middle click or Super+W
// (overview.close_window_keys) while the cursor is on it: close it.
// Drag: a copy follows the cursor (MonitorGrid's proxy); drop it on another
// workspace, or on a "+" slot for a new one, to move the window there.

import QtQuick
import Quickshell
import Quickshell.Wayland
import "services"

Item {
    id: thumb
    required property var modelData
    required property var grid

    readonly property string address: modelData.address
    // Current data for this window (the model keeps delegates by address).
    readonly property var win: Data.windowByAddress[address] ?? modelData
    readonly property int wsId: win.workspace?.id ?? -1
    readonly property var cell: grid.cellFor(wsId)
    readonly property var srcMon: Data.monitorById(win.monitor) ?? grid.mon
    readonly property bool focused: (win.focusHistoryID ?? -1) === 0
    readonly property bool dragged: grid.drag !== null && grid.drag.address === address

    visible: cell !== null
    x: cell ? grid.cellX(cell.j) + Math.max(0, (win.at[0] - (srcMon?.x ?? 0))) * grid.zoom : 0
    y: cell ? grid.cellY(cell.i) + Math.max(0, (win.at[1] - (srcMon?.y ?? 0))) * grid.zoom : 0
    width: Math.min(win.size[0] * grid.zoom, grid.cellW)
    height: Math.min(win.size[1] * grid.zoom, grid.cellH)
    opacity: dragged ? 0.3 : 1

    // Tell Data which window is under the cursor (not while dragging).
    readonly property bool hovered: mouse.containsMouse && grid.drag === null
    onHoveredChanged: {
        if (hovered)
            Data.hoveredAddress = address;
        else if (Data.hoveredAddress === address)
            Data.hoveredAddress = "";
    }
    Component.onDestruction: {
        if (Data.hoveredAddress === address)
            Data.hoveredAddress = "";
    }

    Rectangle {
        anchors.fill: parent
        color: "#1e1e1e"
        clip: true

        ScreencopyView {
            id: view
            anchors.fill: parent
            captureSource: Data.open ? (Data.toplevelByAddress[thumb.address] ?? null) : null
            live: true
        }

        // App icon until the first frame arrives.
        Image {
            anchors.centerIn: parent
            visible: !view.hasContent
            readonly property var entry: DesktopEntries.heuristicLookup(thumb.win.class)
            source: Quickshell.iconPath(entry?.icon ?? thumb.win.class ?? "application-x-executable", "application-x-executable")
            readonly property real side: Math.min(thumb.width, thumb.height) * 0.35
            width: side
            height: side
            sourceSize: Qt.size(side, side)
        }
    }

    Rectangle {
        anchors.fill: parent
        color: mouse.containsMouse && !thumb.dragged ? "#18ffffff" : "transparent"
        border.width: thumb.focused ? 2 : 1
        border.color: thumb.focused ? Data.focusRing : "#40ffffff"
    }

    MouseArea {
        id: mouse
        anchors.fill: parent
        hoverEnabled: true
        preventStealing: true
        acceptedButtons: Qt.LeftButton | Qt.MiddleButton

        property real pressX: 0
        property real pressY: 0
        property bool moved: false

        onPressed: event => {
            pressX = event.x;
            pressY = event.y;
            moved = false;
        }
        onPositionChanged: event => {
            if (!(pressedButtons & Qt.LeftButton))
                return;
            const p = mapToItem(thumb.grid, event.x, event.y);
            if (!moved) {
                if (Math.abs(event.x - pressX) + Math.abs(event.y - pressY) < 8)
                    return;
                moved = true;
                // Size and grab point in screen pixels, so the copy matches
                // what is shown under the cursor.
                const s = mapToItem(thumb.grid, thumb.width, thumb.height);
                const o = mapToItem(thumb.grid, 0, 0);
                const g = mapToItem(thumb.grid, pressX, pressY);
                thumb.grid.beginDrag(thumb.address, thumb.wsId, s.x - o.x, s.y - o.y, g.x - o.x, g.y - o.y, p.x, p.y);
                return;
            }
            thumb.grid.moveDrag(p.x, p.y);
        }
        onReleased: event => {
            if (moved) {
                moved = false;
                const p = mapToItem(thumb.grid, event.x, event.y);
                thumb.grid.endDrag(p.x, p.y);
                return;
            }
            if (event.button === Qt.MiddleButton)
                Data.closeWindow(thumb.address);
            else if (event.button === Qt.LeftButton)
                Data.focusWindow(thumb.address, thumb.wsId, thumb.grid.monitorName);
        }
        onCanceled: {
            if (moved)
                thumb.grid.cancelDrag();
            moved = false;
        }
    }
}
