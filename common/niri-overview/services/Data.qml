pragma Singleton
pragma ComponentBehavior: Bound

// State and Hyprland data for the Niri-style overview.
//
// Workspace ids follow shell-hub's Niri workspaces (../niri.lua):
// row R, column C on monitor slot S is S*100 + R*10 + C. The grid limits and
// the name separator are read from niri_options.lua, so they stay in step.

import QtQuick
import Quickshell
import Quickshell.Io
import Quickshell.Hyprland
import Quickshell.Wayland

Singleton {
    id: root

    // Visible, and closing (the zoom-in is playing).
    property bool open: false
    property bool closing: false
    // The window whose thumbnail is under the cursor ("" = none), for
    // overview.close_window_keys (Super+W).
    property string hoveredAddress: ""
    // Monitor that had focus when the overview opened: it gets the keyboard.
    property string keyboardMonitor: ""
    // Workspace each monitor zooms into when closing, by monitor name.
    property var zoomTarget: ({})

    // hyprctl data.
    property var windows: []
    property var workspaces: []
    property var monitors: []

    // From niri_options.lua.
    property int maxRows: 9
    property int maxCols: 9
    property string separator: "-"
    // overview.zoom_on_close: zoom into the chosen workspace when closing.
    property bool zoomOnClose: false
    // overview.submap: Hyprland's binds are off while open (niri.lua
    // defines the "niri-overview" submap).
    property bool useSubmap: true
    // overview.backdrop / backdrop_blur / backdrop_dim.
    property bool wallpaperBackdrop: true
    property real backdropBlur: 0.35
    property real backdropDim: 0.25
    // overview.empty_workspaces: empty workspaces show the monitor's
    // wallpaper (true) or gray with their number (false).
    property bool wallpaperEmpty: true
    // The shell's wallpaper per monitor name ("" = every monitor).
    property var wallpapers: ({})

    // Look (Niri overview defaults: zoom 0.5, dark backdrop, blue focus ring).
    readonly property real maxZoom: 0.5
    readonly property real gap: 28
    readonly property real margin: 56
    readonly property int animMs: 260
    readonly property color backdrop: "#161616"
    readonly property color cellColor: "#262626"
    readonly property color cellHover: "#303030"
    readonly property color focusRing: "#7fc8ff"
    readonly property color selectRing: "#c8e6ff"
    readonly property color labelColor: "#9a9a9a"
    // Drop slots beside each row and under the last row, as a fraction of a
    // workspace: thin, and their room is kept free all the time, so nothing
    // moves under the cursor when a drag starts.
    readonly property real slotFrac: 0.28

    // ------------------------------------------------------------------ ids

    function decode(id) {
        id = Number(id);
        if (!Number.isInteger(id) || id < 100)
            return null;
        const row = Math.floor((id % 100) / 10);
        const col = id % 10;
        if (row < 1 || row > maxRows || col < 1 || col > maxCols)
            return null;
        return { slot: Math.floor(id / 100), row: row, col: col };
    }

    function makeId(slot, row, col) {
        return slot * 100 + row * 10 + col;
    }

    function nameFor(row, col) {
        return col === 1 ? `${row}` : `${row}${separator}${col}`;
    }

    function monitorByName(name) {
        return monitors.find(m => m.name === name) ?? null;
    }

    function monitorById(id) {
        return monitors.find(m => m.id === id) ?? null;
    }

    function workspaceById(id) {
        return workspaces.find(w => w.id === id) ?? null;
    }

    function windowsOn(id) {
        return workspaceById(id)?.windows ?? 0;
    }

    readonly property var windowByAddress: {
        const map = {};
        for (const w of windows)
            map[w.address] = w;
        return map;
    }

    // ------------------------------------------------------------- toplevels

    // Wayland toplevel (for live thumbnails) by Hyprland address "0x...".
    readonly property var toplevelByAddress: {
        const map = {};
        for (const t of ToplevelManager.toplevels.values) {
            const a = t?.HyprlandToplevel?.address;
            if (a)
                map[`0x${a}`] = t;
        }
        return map;
    }

    // --------------------------------------------------------------- actions

    function dispatch(lua, legacy) {
        Hyprland.dispatch(Hyprland.usingLua ? lua : legacy);
    }

    // Enter the overview's submap while open, leave it when closed.
    onOpenChanged: {
        if (!open)
            hoveredAddress = "";
        if (!useSubmap)
            return;
        const name = open ? "niri-overview" : "reset";
        dispatch(`hl.dsp.submap("${name}")`, `submap ${name}`);
    }

    // Open once fresh data is in (or after 150 ms), so the first frame
    // already shows where the windows are now.
    property bool pendingShow: false
    property int pendingQueries: 0

    function show() {
        keyboardMonitor = Hyprland.focusedMonitor?.name ?? "";
        zoomTarget = ({});
        closing = false;
        pendingShow = true;
        readOptions.running = true;
        readWallpapers.running = true;
        refresh();
        showTimeout.restart();
    }

    function finishShow() {
        if (!pendingShow)
            return;
        pendingShow = false;
        showTimeout.stop();
        open = true;
    }

    // A close or toggle that arrives before the overview has appeared.
    function cancelShow() {
        pendingShow = false;
        showTimeout.stop();
    }

    function queryDone() {
        pendingQueries = Math.max(0, pendingQueries - 1);
        if (pendingQueries === 0)
            finishShow();
    }

    Timer {
        id: showTimeout
        interval: 150
        onTriggered: root.finishShow()
    }

    // Zoom back in. target: {monitor, workspace} to zoom into, or null for
    // each monitor's active workspace.
    function close(target) {
        if (!open && pendingShow) {
            cancelShow();
            return;
        }
        if (!open || closing)
            return;
        if (!zoomOnClose) {
            open = false;
            return;
        }
        if (target) {
            const z = {};
            z[target.monitor] = target.workspace;
            zoomTarget = z;
        }
        closing = true;
        closeTimer.restart();
    }

    function toggle() {
        if (open && !closing)
            close(null);
        else if (pendingShow)
            cancelShow();
        else if (!open)
            show();
    }

    function focusWorkspace(id, monitorName) {
        dispatch(`hl.dsp.focus({ workspace = ${id} })`, `workspace ${id}`);
        close({ monitor: monitorName, workspace: id });
    }

    function focusWindow(address, workspaceId, monitorName) {
        dispatch(`hl.dsp.focus({ window = "address:${address}" })`, `focuswindow address:${address}`);
        close({ monitor: monitorName, workspace: workspaceId });
    }

    function closeHovered() {
        if (open && hoveredAddress !== "")
            closeWindow(hoveredAddress);
    }

    function closeWindow(address) {
        dispatch(`hl.dsp.window.close({ window = "address:${address}" })`, `closewindow address:${address}`);
    }

    function moveWindow(address, workspaceId) {
        dispatch(`hl.dsp.window.move({ workspace = ${workspaceId}, follow = false, window = "address:${address}" })`,
                 `movetoworkspacesilent ${workspaceId}, address:${address}`);
    }

    // ----------------------------------------------------------------- drag
    // A window being dragged, shared by every monitor's grid so it can be
    // dropped on another monitor. The monitor where the drag started keeps
    // the pointer until the button is let go, so its grid reports the cursor
    // in layout coordinates (every monitor), and the grid of the monitor
    // under the cursor draws the copy and the drop target.
    // drag: { address, wsId, w, h, dx, dy } or null.
    property var drag: null
    property real dragX: 0
    property real dragY: 0
    // The monitor under the cursor, and the workspace (or drop slot) under it
    // there; -1 = none.
    property string dragMonitor: ""
    property int dropId: -1
    // Every monitor's grid (MonitorGrid registers itself), for the hit test.
    property var grids: []

    function registerGrid(grid) {
        grids = grids.filter(g => g !== grid).concat([grid]);
    }

    function unregisterGrid(grid) {
        grids = grids.filter(g => g !== grid);
    }

    function monitorAt(x, y) {
        for (const m of monitors) {
            const w = (m.transform % 2 === 1 ? m.height : m.width) / m.scale;
            const h = (m.transform % 2 === 1 ? m.width : m.height) / m.scale;
            if (x >= m.x && x < m.x + w && y >= m.y && y < m.y + h)
                return m;
        }
        return null;
    }

    function beginDrag(d, x, y) {
        drag = d;
        moveDrag(x, y);
    }

    function moveDrag(x, y) {
        dragX = x;
        dragY = y;
        const m = monitorAt(x, y);
        dragMonitor = m ? m.name : "";
        const grid = m ? grids.find(g => g.monitorName === m.name) : null;
        const c = grid ? grid.cellAt(x - grid.monX, y - grid.monY) : null;
        dropId = c ? c.id : -1;
    }

    function endDrag(x, y) {
        moveDrag(x, y);
        const d = drag;
        const target = dropId;
        cancelDrag();
        if (d && target >= 0 && target !== d.wsId)
            moveWindow(d.address, target);
    }

    function cancelDrag() {
        drag = null;
        dragMonitor = "";
        dropId = -1;
    }

    function refresh() {
        pendingQueries = 3;
        getClients.running = true;
        getWorkspaces.running = true;
        getMonitors.running = true;
    }

    Timer {
        id: closeTimer
        interval: root.animMs
        onTriggered: {
            root.open = false;
            root.closing = false;
        }
    }

    // Refresh while open, at most every 60 ms.
    Timer {
        id: refreshTimer
        interval: 60
        onTriggered: root.refresh()
    }

    Connections {
        target: Hyprland
        function onRawEvent(event) {
            if (root.open)
                refreshTimer.restart();
        }
    }

    Process {
        id: getClients
        command: ["hyprctl", "clients", "-j"]
        stdout: StdioCollector {
            onStreamFinished: {
                try { root.windows = JSON.parse(text); } catch (e) {}
                root.queryDone();
            }
        }
    }

    Process {
        id: getWorkspaces
        command: ["hyprctl", "workspaces", "-j"]
        stdout: StdioCollector {
            onStreamFinished: {
                try { root.workspaces = JSON.parse(text); } catch (e) {}
                root.queryDone();
            }
        }
    }

    Process {
        id: getMonitors
        command: ["hyprctl", "monitors", "-j"]
        stdout: StdioCollector {
            onStreamFinished: {
                try { root.monitors = JSON.parse(text); } catch (e) {}
                root.queryDone();
            }
        }
    }

    // rows, columns and name_separator from the workspaces table, and the
    // overview table's options.
    Process {
        id: readOptions
        // shell-hub's Niri options, beside this config (common/niri_options.lua)
        command: ["cat", Quickshell.shellDir + "/../niri_options.lua"]
        stdout: StdioCollector {
            onStreamFinished: {
                const body = text.replace(/--[^\n]*/g, "");
                const rows = body.match(/\brows\s*=\s*(\d+)/);
                const cols = body.match(/\bcolumns\s*=\s*(\d+)/);
                const sep = body.match(/\bname_separator\s*=\s*"([^"]*)"/);
                // The overview = { ... } table, up to its own closing brace
                // (it holds nested tables such as close_window_keys).
                let ov = "";
                const head = body.match(/\boverview\s*=\s*\{/);
                if (head) {
                    let depth = 1, i = head.index + head[0].length;
                    for (; i < body.length && depth > 0; i++) {
                        if (body[i] === "{") depth++;
                        else if (body[i] === "}") depth--;
                    }
                    ov = body.slice(head.index + head[0].length, i - 1);
                }
                const zoom = ov.match(/\bzoom_on_close\s*=\s*(true|false)/);
                if (zoom) root.zoomOnClose = zoom[1] === "true";
                const sub = ov.match(/\bsubmap\s*=\s*(true|false)/);
                if (sub) root.useSubmap = sub[1] === "true";
                const bd = ov.match(/\bbackdrop\s*=\s*"([^"]*)"/);
                if (bd) root.wallpaperBackdrop = bd[1] === "wallpaper";
                const blur = ov.match(/\bbackdrop_blur\s*=\s*([0-9.]+)/);
                if (blur) root.backdropBlur = Math.max(0, Math.min(1, Number(blur[1])));
                const dim = ov.match(/\bbackdrop_dim\s*=\s*([0-9.]+)/);
                if (dim) root.backdropDim = Math.max(0, Math.min(1, Number(dim[1])));
                const empty = ov.match(/\bempty_workspaces\s*=\s*"([^"]*)"/);
                if (empty) root.wallpaperEmpty = empty[1] === "wallpaper";
                if (rows) root.maxRows = Math.max(1, Math.min(9, Number(rows[1])));
                if (cols) root.maxCols = Math.max(1, Math.min(9, Number(cols[1])));
                if (sep) root.separator = sep[1];
            }
        }
    }

    // The picture the running shell shows, per monitor ("" = every monitor):
    // `shell-hub wallpaper current` prints monitor<TAB>path lines (Noctalia's
    // own state for the shells whose wallpapers Noctalia keeps). Re-read on
    // every open (a changer may have moved on). SHELLHUB comes from the
    // launcher (niri-overview.sh), which takes it from common_options.lua.
    Process {
        id: readWallpapers
        command: ["sh", "-c", "exec \"${SHELLHUB:-shell-hub}\" wallpaper current"]
        stdout: StdioCollector {
            onStreamFinished: {
                const map = {};
                for (const raw of text.split("\n")) {
                    const tab = raw.indexOf("\t");
                    if (tab < 0)
                        continue;
                    const path = raw.slice(tab + 1).trim();
                    if (path)
                        map[raw.slice(0, tab)] = path;
                }
                root.wallpapers = map;
            }
        }
    }

    function wallpaperFor(monitorName) {
        return wallpapers[monitorName] || wallpapers[""] || "";
    }

    // file:// URL of a path, each part percent-encoded: a raw "#", "?" or
    // "%" in a file name would otherwise end or garble the URL.
    function fileUrl(path) {
        return path ? "file://" + path.split("/").map(encodeURIComponent).join("/") : "";
    }

    Component.onCompleted: {
        refresh();
        readOptions.running = true;
        readWallpapers.running = true;
    }
}
