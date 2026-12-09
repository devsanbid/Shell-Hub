pragma ComponentBehavior: Bound

// One monitor's overview: the workspaces that exist (the ones with windows,
// plus the one on screen) as rows of columns, zoomed out around the active
// one. No empty placeholders. While a window is dragged, a thin slot appears
// to the right of every row and under the last row: drop the window there to
// put it on a new workspace (Niri's insert hint). The slots' room is always
// kept free, so nothing moves under the cursor when a drag starts.
// Behind it all: this monitor's wallpaper, blurred (overview.backdrop).
// Empty workspaces show it sharp (overview.empty_workspaces).
// Opening zooms out from the desktop; closing zooms into the chosen
// workspace, like Niri's overview.

import QtQuick
import QtQuick.Effects
import Quickshell
import Quickshell.Wayland
import Quickshell.Widgets
import "services"

Item {
    id: root
    required property string monitorName
    property bool hasKeyboard: false

    readonly property var mon: Data.monitorByName(monitorName)
    readonly property real monW: mon ? ((mon.transform % 2 === 1 ? mon.height : mon.width) / mon.scale) : width
    readonly property real monH: mon ? ((mon.transform % 2 === 1 ? mon.width : mon.height) / mon.scale) : height
    readonly property int activeId: mon?.activeWorkspace?.id ?? -1

    // This monitor's slot: from its active workspace, or any of its workspaces.
    readonly property int slot: {
        const a = Data.decode(activeId);
        if (a)
            return a.slot;
        for (const w of Data.workspaces) {
            const p = w.monitor === monitorName ? Data.decode(w.id) : null;
            if (p)
                return p.slot;
        }
        return -1;
    }

    // ---------------------------------------------------------------- drag
    // The drag is shared by every monitor (Data), so a window can be dropped
    // on another monitor's workspaces. This monitor's top left corner in
    // layout coordinates turns this item's points into Data's and back.
    readonly property real monX: mon?.x ?? 0
    readonly property real monY: mon?.y ?? 0
    // The window being dragged on any monitor: { address, wsId, w, h, dx, dy } or null.
    readonly property var drag: Data.drag
    // The cursor is on this monitor: the copy and the drop target are drawn here.
    readonly property bool dragHere: drag !== null && Data.dragMonitor === monitorName
    // Cursor position (in this item) and the workspace under it.
    readonly property real dragX: Data.dragX - monX
    readonly property real dragY: Data.dragY - monY
    readonly property int dropId: dragHere ? Data.dropId : -1

    Component.onCompleted: Data.registerGrid(root)
    Component.onDestruction: Data.unregisterGrid(root)

    // --------------------------------------------------------------- layout
    // cells: { id, row, col, i, j, ghost, kind }. row/col are the workspace's
    // place in the profile's grid; i/j where it is drawn (rows and columns that
    // exist, counted from 1). Ghosts are the drop slots shown while dragging:
    // kind "right" (a thin column after a row) or "below" (a thin row under
    // the last one, as wide as the grid). rows/cols count real cells only.
    readonly property var layout: {
        if (slot < 0)
            return { cells: [{ id: activeId, row: 1, col: 1, i: 1, j: 1, ghost: false, kind: "" }], rows: 1, cols: 1 };

        const used = {};
        const add = id => {
            const p = Data.decode(id);
            if (p && p.slot === slot) {
                used[p.row] = used[p.row] || {};
                used[p.row][p.col] = true;
            }
        };
        for (const w of Data.workspaces)
            if (w.windows > 0)
                add(w.id);
        add(activeId);

        const dragging = drag !== null;
        const rows = Object.keys(used).map(Number).sort((a, b) => a - b);
        const cells = [];
        let maxCols = 1;
        rows.forEach((r, ri) => {
            const cols = Object.keys(used[r]).map(Number).sort((a, b) => a - b);
            cols.forEach((c, ci) => cells.push({ id: Data.makeId(slot, r, c), row: r, col: c, i: ri + 1, j: ci + 1, ghost: false, kind: "" }));
            const n = cols.length;
            const last = cols[cols.length - 1];
            // No slot beside an empty workspace: drop on that one instead.
            if (dragging && last < Data.maxCols && Data.windowsOn(Data.makeId(slot, r, last)) > 0)
                cells.push({ id: Data.makeId(slot, r, last + 1), row: r, col: last + 1, i: ri + 1, j: n + 1, ghost: true, kind: "right" });
            maxCols = Math.max(maxCols, n);
        });
        const nRows = Math.max(1, rows.length);
        const lastRow = rows.length ? rows[rows.length - 1] : 0;
        const lastRowUsed = lastRow > 0 && Object.keys(used[lastRow]).some(c => Data.windowsOn(Data.makeId(slot, lastRow, Number(c))) > 0);
        if (dragging && lastRow < Data.maxRows && (lastRow === 0 || lastRowUsed))
            cells.push({ id: Data.makeId(slot, lastRow + 1, 1), row: lastRow + 1, col: 1, i: rows.length + 1, j: 1, ghost: true, kind: "below" });
        return { cells: cells, rows: nRows, cols: maxCols };
    }

    function cellFor(id) {
        for (const c of layout.cells)
            if (c.id === id && !c.ghost)
                return c;
        return null;
    }

    function cellAtDisplay(i, j) {
        for (const c of layout.cells)
            if (c.i === i && c.j === j && !c.ghost)
                return c;
        return null;
    }

    function rowLength(i) {
        let n = 0;
        for (const c of layout.cells)
            if (c.i === i && !c.ghost)
                n += 1;
        return n;
    }

    readonly property int realRows: {
        let n = 0;
        for (const c of layout.cells)
            if (!c.ghost)
                n = Math.max(n, c.i);
        return Math.max(1, n);
    }

    // The grid is centered and a drop slot (slotFrac of a workspace, plus a gap)
    // must fit to its right and under it, dragging or not.
    readonly property real targetZoom: Math.max(0.04, Math.min(Data.maxZoom,
        (width / 2 - Data.margin - Data.gap * (layout.cols + 1) / 2) / ((layout.cols / 2 + Data.slotFrac) * monW),
        (height / 2 - Data.margin - Data.gap * (layout.rows + 1) / 2) / ((layout.rows / 2 + Data.slotFrac) * monH)))
    // Animated while open, so the drop slots make room smoothly.
    property real zoom: targetZoom
    Behavior on zoom {
        enabled: Data.open && !Data.closing
        NumberAnimation {
            duration: 180
            easing.type: Easing.OutCubic
        }
    }
    readonly property real cellW: monW * zoom
    readonly property real cellH: monH * zoom

    function cellX(j) { return (j - 1) * (cellW + Data.gap); }
    function cellY(i) { return (i - 1) * (cellH + Data.gap); }
    readonly property real gridW: layout.cols * cellW + (layout.cols - 1) * Data.gap
    readonly property real gridH: layout.rows * cellH + (layout.rows - 1) * Data.gap

    // Where a cell is drawn, in canvas coordinates: { x, y, w, h }.
    function cellGeom(c) {
        if (c.ghost && c.kind === "right")
            return { x: cellX(c.j), y: cellY(c.i), w: cellW * Data.slotFrac, h: cellH };
        if (c.ghost && c.kind === "below")
            return { x: 0, y: cellY(c.i), w: gridW, h: cellH * Data.slotFrac };
        return { x: cellX(c.j), y: cellY(c.i), w: cellW, h: cellH };
    }

    // The cell under a point of this item (drop slots included). In a gap
    // between cells, the nearest one within a gap's width counts too.
    function cellAt(px, py) {
        const p = canvas.mapFromItem(root, px, py);
        let best = null, bestD = Data.gap;
        for (const c of layout.cells) {
            const g = cellGeom(c);
            const dx = Math.max(g.x - p.x, 0, p.x - (g.x + g.w));
            const dy = Math.max(g.y - p.y, 0, p.y - (g.y + g.h));
            const d = Math.hypot(dx, dy);
            if (d === 0)
                return c;
            if (d < bestD) {
                best = c;
                bestD = d;
            }
        }
        return best;
    }

    // px, py: the cursor in this item, which can be past its edges (on another
    // monitor) while the button is held.
    function beginDrag(address, wsId, w, h, dx, dy, px, py) {
        Data.beginDrag({ address: address, wsId: wsId, w: w, h: h, dx: dx, dy: dy }, monX + px, monY + py);
    }

    function moveDrag(px, py) {
        Data.moveDrag(monX + px, monY + py);
    }

    function endDrag(px, py) {
        Data.endDrag(monX + px, monY + py);
    }

    function cancelDrag() {
        Data.cancelDrag();
    }

    // Keyboard selection (arrows + Enter) by drawn row/column, clamped.
    property int selI: 1
    property int selJ: 1

    // 0 = zoomed in (the target workspace fills the screen), 1 = overview.
    property real progress: 0

    // The cell the zoom goes in and out of.
    readonly property var zoomCell: {
        const target = Data.zoomTarget[monitorName];
        const c = (Data.closing && target !== undefined) ? cellFor(target) : cellFor(activeId);
        return c ?? { i: 1, j: 1 };
    }

    NumberAnimation {
        id: openAnim
        target: root
        property: "progress"
        from: 0
        to: 1
        duration: Data.animMs
        easing.type: Easing.OutCubic
    }
    NumberAnimation {
        id: closeAnim
        target: root
        property: "progress"
        to: 0
        duration: Data.animMs
        easing.type: Easing.InOutCubic
    }

    Connections {
        target: Data
        function onOpenChanged() {
            if (!Data.open) {
                root.cancelDrag();
                return;
            }
            closeAnim.stop();
            root.progress = 0;
            const c = root.cellFor(root.activeId);
            root.selI = c ? c.i : 1;
            root.selJ = c ? c.j : 1;
            openAnim.restart();
            keys.forceActiveFocus();
        }
        function onClosingChanged() {
            if (!Data.closing)
                return;
            root.cancelDrag();
            openAnim.stop();
            closeAnim.from = root.progress;
            closeAnim.restart();
        }
    }

    Rectangle {
        anchors.fill: parent
        color: Data.backdrop
    }

    // This monitor's wallpaper, blurred and dimmed (overview.backdrop). Drawn a
    // little larger than the screen so the blur doesn't darken the edges.
    Image {
        id: wall
        anchors.fill: parent
        anchors.margins: -48
        visible: false
        readonly property string path: Data.wallpaperBackdrop ? Data.wallpaperFor(root.monitorName) : ""
        source: Data.fileUrl(path)
        fillMode: Image.PreserveAspectCrop
        asynchronous: true
        cache: true
        sourceSize.width: Math.ceil(root.width / 2)
        sourceSize.height: Math.ceil(root.height / 2)
    }
    MultiEffect {
        anchors.fill: wall
        source: wall
        visible: wall.status === Image.Ready
        autoPaddingEnabled: false
        blurEnabled: Data.backdropBlur > 0
        blur: Data.backdropBlur
        blurMax: 64
    }
    Rectangle {
        anchors.fill: parent
        visible: wall.status === Image.Ready
        color: "black"
        opacity: Data.backdropDim
    }

    // Clicking the backdrop closes the overview.
    MouseArea {
        anchors.fill: parent
        onClicked: Data.close(null)
    }

    Item {
        id: keys
        focus: root.hasKeyboard
        Keys.onPressed: event => {
            if (event.key === Qt.Key_Escape) {
                Data.close(null);
            } else if (event.key === Qt.Key_Return || event.key === Qt.Key_Enter || event.key === Qt.Key_Space) {
                const c = root.cellAtDisplay(root.selI, root.selJ);
                if (c)
                    Data.focusWorkspace(c.id, root.monitorName);
            } else if (event.key === Qt.Key_Up || event.key === Qt.Key_Down) {
                const i = Math.max(1, Math.min(root.realRows, root.selI + (event.key === Qt.Key_Up ? -1 : 1)));
                root.selI = i;
                root.selJ = Math.max(1, Math.min(root.rowLength(i), root.selJ));
            } else if (event.key === Qt.Key_Left) {
                root.selJ = Math.max(1, root.selJ - 1);
            } else if (event.key === Qt.Key_Right) {
                root.selJ = Math.min(root.rowLength(root.selI), root.selJ + 1);
            } else {
                return;
            }
            event.accepted = true;
        }
    }

    Item {
        id: canvas
        width: root.gridW
        height: root.gridH
        x: (root.width - width) / 2
        y: (root.height - height) / 2

        // Zoom around the target cell: at progress 0 it is scaled up to the
        // screen and moved to the screen center, exactly over the desktop.
        readonly property real ax: root.cellX(root.zoomCell.j) + root.cellW / 2
        readonly property real ay: root.cellY(root.zoomCell.i) + root.cellH / 2
        readonly property real k: 1 / root.zoom + (1 - 1 / root.zoom) * root.progress
        transform: [
            Scale {
                origin.x: canvas.ax
                origin.y: canvas.ay
                xScale: canvas.k
                yScale: canvas.k
            },
            Translate {
                x: (1 - root.progress) * (root.width / 2 - (canvas.x + canvas.ax))
                y: (1 - root.progress) * (root.height / 2 - (canvas.y + canvas.ay))
            }
        ]

        // Workspaces, and the drop slots while dragging.
        Repeater {
            model: root.layout.cells
            delegate: Rectangle {
                id: cell
                required property var modelData
                readonly property bool target: root.drag !== null && root.dropId === modelData.id
                readonly property var geom: root.cellGeom(modelData)
                readonly property bool empty: !modelData.ghost && Data.windowsOn(modelData.id) === 0
                // An empty workspace shows this monitor's wallpaper
                // (overview.empty_workspaces), once the picture has loaded.
                readonly property bool showWall: empty && Data.wallpaperEmpty && cellWall.status === Image.Ready

                x: geom.x
                y: geom.y
                width: geom.w
                height: geom.h
                radius: 10
                color: modelData.ghost ? (target ? "#2a3640" : "transparent")
                     : ((cellMouse.containsMouse || target) ? Data.cellHover : Data.cellColor)
                border.width: modelData.ghost ? 2 : 0
                border.color: target ? Data.focusRing : "#505050"

                NumberAnimation on opacity {
                    running: cell.modelData.ghost
                    from: 0
                    to: 1
                    duration: 160
                }

                // The wallpaper, cropped like the desktop draws it, with the
                // cell's rounded corners. Same source and size as the
                // backdrop's picture, so it loads once. A light veil on hover
                // and as a drop target.
                ClippingRectangle {
                    anchors.fill: parent
                    radius: cell.radius
                    color: "transparent"
                    visible: cell.showWall

                    Image {
                        id: cellWall
                        anchors.fill: parent
                        source: (cell.empty && Data.wallpaperEmpty) ? Data.fileUrl(Data.wallpaperFor(root.monitorName)) : ""
                        fillMode: Image.PreserveAspectCrop
                        asynchronous: true
                        cache: true
                        sourceSize.width: Math.ceil(root.width / 2)
                        sourceSize.height: Math.ceil(root.height / 2)
                    }
                    Rectangle {
                        anchors.fill: parent
                        color: "white"
                        opacity: (cellMouse.containsMouse || cell.target) ? 0.08 : 0
                    }
                }

                // Names only on empty workspaces without the wallpaper (the
                // others are covered by their windows); a plus on the drop slots.
                Text {
                    anchors.centerIn: parent
                    visible: cell.modelData.ghost || (cell.empty && !cell.showWall)
                    text: cell.modelData.ghost ? "+" : (root.slot < 0 ? "" : Data.nameFor(cell.modelData.row, cell.modelData.col))
                    color: Data.labelColor
                    opacity: cell.modelData.ghost ? 0.6 : 0.35
                    font.pixelSize: Math.max(12, Math.min(cell.width, cell.height) * (cell.modelData.ghost ? 0.5 : 0.28))
                    font.weight: Font.DemiBold
                }

                MouseArea {
                    id: cellMouse
                    anchors.fill: parent
                    enabled: !cell.modelData.ghost
                    hoverEnabled: true
                    onClicked: Data.focusWorkspace(cell.modelData.id, root.monitorName)
                }
            }
        }

        // Windows, live.
        Repeater {
            model: ScriptModel {
                objectProp: "address"
                values: Data.windows.filter(w => !w.hidden && w.mapped !== false && w.workspace && root.cellFor(w.workspace.id) !== null)
                    .sort((a, b) => (Number(a.floating) - Number(b.floating)) || ((b.focusHistoryID ?? 0) - (a.focusHistoryID ?? 0)))
            }
            delegate: WindowThumb {
                grid: root
            }
        }

        // Rings above the windows: blue = active workspace, light = keyboard
        // selection or drop target.
        Repeater {
            model: root.layout.cells
            delegate: Rectangle {
                required property var modelData
                readonly property bool active: !modelData.ghost && modelData.id === root.activeId
                readonly property bool selected: !modelData.ghost && root.hasKeyboard && root.drag === null
                    && modelData.i === root.selI && modelData.j === root.selJ
                readonly property bool dropping: root.drag !== null && root.dropId === modelData.id && modelData.id !== root.drag.wsId
                visible: active || selected || dropping
                readonly property var geom: root.cellGeom(modelData)
                x: geom.x - 3
                y: geom.y - 3
                width: geom.w + 6
                height: geom.h + 6
                radius: 13
                color: "transparent"
                border.width: 3
                border.color: (active && !dropping) ? Data.focusRing : Data.selectRing
            }
        }
    }

    // The dragged window follows the cursor, above everything, on the monitor
    // the cursor is on. It lives outside the zoomed canvas, so the canvas can
    // make room under it.
    Item {
        id: proxy
        visible: root.dragHere
        x: root.dragX - (root.drag ? root.drag.dx : 0)
        y: root.dragY - (root.drag ? root.drag.dy : 0)
        width: root.drag ? root.drag.w : 0
        height: root.drag ? root.drag.h : 0

        Rectangle {
            anchors.fill: parent
            color: "#1e1e1e"
            clip: true

            ScreencopyView {
                anchors.fill: parent
                captureSource: root.drag ? (Data.toplevelByAddress[root.drag.address] ?? null) : null
                live: true
            }
        }
        Rectangle {
            anchors.fill: parent
            color: "transparent"
            border.width: 2
            border.color: Data.focusRing
        }
    }
}
