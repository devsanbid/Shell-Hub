-- ==================================================
--  shell-hub: Niri features for every shell
-- ==================================================
-- Each feature is a switch in niri_options.lua (features), set on the
-- settings center's Niri page, and works in whatever shell is running:
--
-- workspaces: every monitor gets its own grid of workspaces and never shows
-- another monitor's:
--   * Rows are the vertical workspaces, like Niri: Super+scroll, Super+1..9.
--   * Columns are workspaces beside each row: Super+Shift+scroll.
--   * Scrolling skips empty workspaces, stops at one empty workspace past the
--     last one with windows, and never wraps around.
--   * Workspace (row R, column C) on monitor slot S has the Hyprland id
--     S*100 + R*10 + C (DP-1 111-199, DP-2 211-299, HDMI-A-1 311-399). A
--     workspace rule ties each id to its monitor and names it "R" or "R-C",
--     so every monitor counts from 1 in a bar that shows names.
--   * A workspace found on the wrong monitor is sent back to its own.
--   * Like Niri, workspaces close up when one loses its last window, and
--     closing the last window on screen goes back to the previous workspace.
-- overview: Super+Tab shows every workspace zoomed out (Quickshell config
--   niri-overview beside this file).
-- columns: Hyprland's scrolling layout, windows side by side in columns.
-- touches: Super + left button drags a window and the wheel takes it along;
--   Super+wheel never reaches the window under the cursor; an unplugged
--   monitor's workspaces move over and come back.
--
-- Values and keybinds live in niri_options.lua; this file is logic only.
-- The global layer (global_apply.lua) runs, last in every profile:
--   dofile(".../niri.lua").setup(helper)       -- helper: bind, unbind, exec_cmd
-- and M.rebind() again once the session has started. A profile can bind its
-- own keys with these actions too (kooldots-niri's niri_workspaces.lua):
--   dofile(".../niri.lua").setup_profile(helper, its_options)

local M = {}

local here = ((debug.getinfo(1, "S") or {}).source or ""):match("^@(.*)/[^/]+$")
if not here then
  local x = os.getenv("XDG_CONFIG_HOME")
  if not x or x:sub(1, 1) ~= "/" then
    x = (os.getenv("HOME") or "") .. "/.config"
  end
  here = x .. "/shell-hub/common"
end

local loaded, options = pcall(dofile, here .. "/niri_options.lua")
if not loaded or type(options) ~= "table" then
  print("[WARN] niri: could not load niri_options.lua: " .. tostring(options))
  options = {}
end

-- The switches (niri_options.lua features); one that's missing has its default.
local FEATURE_DEFAULTS = { workspaces = true, overview = true, columns = false, touches = true }
local function feature(name)
  local f = type(options.features) == "table" and options.features or {}
  if f[name] == nil then
    return FEATURE_DEFAULTS[name] == true
  end
  return f[name] == true
end

-- A path for a shell command.
local function shq(s)
  return "'" .. tostring(s):gsub("'", "'\\''") .. "'"
end

local function clamp(n, lo, hi)
  n = math.floor(tonumber(n) or hi)
  return math.max(lo, math.min(hi, n))
end

local ws_opts = options.workspaces or {}
local anim_opts = options.animation or {}
local tiling_opts = options.tiling or {}
local guard_opts = options.scroll_guard or {}

local ROWS = clamp(ws_opts.rows, 1, 9)
local COLS = clamp(ws_opts.columns, 1, 9)
local SLOT_SIZE = 100
local ROW_SIZE = 10
local SKIP_EMPTY = ws_opts.skip_empty ~= false
local SEPARATOR = ws_opts.name_separator or "-"
local COOLDOWN_MS = tonumber(ws_opts.scroll_cooldown_ms) or 250
local SETTLE_MS = tonumber(ws_opts.scroll_settle_ms) or 150
local COMPACT_ROWS = ws_opts.compact_rows ~= false
local COMPACT_COLS = ws_opts.compact_columns ~= false
local BACK_ON_EMPTY = ws_opts.back_on_empty ~= false
local MONITOR_ORDER = ws_opts.monitor_order or {}
local ADOPT_FOREIGN = ws_opts.adopt_foreign ~= false
local MOVE_UNPLUGGED = ws_opts.unplugged ~= "keep" and feature("touches")

local function log(msg)
  print("[niri] " .. tostring(msg))
end

-- Run fn and report errors instead of letting one bad bind break the others.
local function run(fn, ...)
  local ok, err = pcall(fn, ...)
  if not ok then
    log(err)
  end
  return ok, err
end

-- Run a dispatcher. Returns false when it failed: hl.dispatch reports a
-- failed dispatcher with a result table { ok = false }, it does not raise.
local function dispatch(make_dispatcher)
  local ok, res = run(function()
    local d = make_dispatcher()
    if not d then
      return false
    end
    return hl.dispatch(d)
  end)
  return ok and res ~= false and not (type(res) == "table" and res.ok == false)
end

local function later(ms, fn)
  -- hl.timer refuses a timeout under 1 ms: it records a config error and
  -- never fires, which would leave the wheel lock held for good when
  -- scroll_cooldown_ms or scroll_settle_ms is set to 0.
  ms = math.max(1, math.floor(tonumber(ms) or 1))
  run(hl.timer, function()
    run(fn)
  end, { timeout = ms, type = "oneshot" })
end

-- Workspace ids -------------------------------------------------------------

local function make_id(slot, row, col)
  return slot * SLOT_SIZE + row * ROW_SIZE + col
end

-- slot, row, col of an id in this profile's scheme, or nil.
local function decode(id)
  id = tonumber(id)
  if not id or id < SLOT_SIZE or id % 1 ~= 0 then
    return nil
  end
  local slot = math.floor(id / SLOT_SIZE)
  local row = math.floor((id % SLOT_SIZE) / ROW_SIZE)
  local col = id % ROW_SIZE
  if row < 1 or row > ROWS or col < 1 or col > COLS then
    return nil
  end
  return slot, row, col
end

-- Every monitor counts its workspaces from "1", so names repeat across
-- monitors. Hyprland is fine with that, but Quickshell (the toolkit most
-- shells' bars are built on) looks workspaces up by name when a workspace is
-- made, a monitor is focused or a window opens or moves: with a "1" on every
-- monitor it puts windows and the active workspace on the wrong monitor's
-- "1", and making a "2" on one monitor takes over another monitor's "2".
-- So a monitor's names carry one invisible mark (U+FEFF) per slot after the
-- first: "1" on the first monitor, "1" and a mark on the second, and so on.
-- Qt, GTK and Pango draw nothing for it, and JavaScript's Number(), parseInt()
-- and trim() skip it.
local NAME_MARK = "\239\187\191"   -- U+FEFF in UTF-8

local function ws_name(slot, row, col)
  local name = col == 1 and tostring(row) or (row .. SEPARATOR .. col)
  return name .. NAME_MARK:rep(math.max(0, (slot or 1) - 1))
end

-- Monitors ------------------------------------------------------------------

-- Slot number for every connected monitor. A monitor in monitor_order has
-- its place in that list. Any other monitor keeps the slot of the workspaces
-- it shows (the one on screen counts most), so plugging a monitor in or out
-- never hands one monitor's workspaces to another; one that shows none of
-- this profile's workspaces yet takes the lowest free slot after the listed
-- ones, in order of x position. Returns slot by name and monitor by slot.
local function monitor_slots()
  local monitors = {}
  for _, mon in ipairs(hl.get_monitors() or {}) do
    monitors[#monitors + 1] = mon
  end
  table.sort(monitors, function(a, b)
    return (a.x or 0) < (b.x or 0)
  end)

  local slots, by_slot = {}, {}
  for slot, wanted in ipairs(MONITOR_ORDER) do
    for _, mon in ipairs(monitors) do
      if not slots[mon.name] and (mon.description == wanted or mon.name == wanted) then
        slots[mon.name] = slot
        by_slot[slot] = mon
        break
      end
    end
  end

  local first = #MONITOR_ORDER + 1
  local rest = {}
  for _, mon in ipairs(monitors) do
    if not slots[mon.name] then
      rest[#rest + 1] = mon
    end
  end
  if #rest == 0 then
    return slots, by_slot
  end

  -- score[monitor][slot]: how much of that slot the monitor shows.
  local score = {}
  local function claim(mon_name, id, weight)
    local s = decode(id)
    if s and s >= first then
      score[mon_name] = score[mon_name] or {}
      score[mon_name][s] = (score[mon_name][s] or 0) + weight
    end
  end
  for _, ws in ipairs(hl.get_workspaces() or {}) do
    if not ws.special and ws.id and ws.monitor then
      claim(ws.monitor.name, ws.id, 1)
    end
  end
  local claims = {}
  for i, mon in ipairs(rest) do
    local active = hl.get_active_workspace(mon.name)
    claim(mon.name, active and active.id, 1000)
    for s, n in pairs(score[mon.name] or {}) do
      claims[#claims + 1] = { mon = mon, slot = s, n = n, order = i }
    end
  end
  table.sort(claims, function(a, b)
    if a.n ~= b.n then
      return a.n > b.n
    end
    if a.order ~= b.order then
      return a.order < b.order
    end
    return a.slot < b.slot
  end)
  for _, c in ipairs(claims) do
    if not slots[c.mon.name] and not by_slot[c.slot] then
      slots[c.mon.name] = c.slot
      by_slot[c.slot] = c.mon
    end
  end
  local next_slot = first
  for _, mon in ipairs(rest) do
    if not slots[mon.name] then
      while by_slot[next_slot] do
        next_slot = next_slot + 1
      end
      slots[mon.name] = next_slot
      by_slot[next_slot] = mon
    end
  end
  return slots, by_slot
end

local function slot_of(mon)
  return mon and (monitor_slots())[mon.name] or nil
end

-- The monitor a bind acts on: the one under the cursor for mouse wheel binds,
-- the focused one for keys.
local function acting_monitor(from_mouse)
  local mon = from_mouse and hl.get_monitor_at_cursor and hl.get_monitor_at_cursor()
  return mon or hl.get_active_monitor()
end

-- The monitor of the focused window, or the focused monitor.
local function window_monitor()
  local win = hl.get_active_window()
  return (win and win.monitor) or hl.get_active_monitor()
end

-- Nearest monitor whose center lies in `direction` from `mon`.
local function neighbor(mon, direction)
  local function center(m)
    local s = (m.scale and m.scale > 0) and m.scale or 1
    return (m.x or 0) + (m.width or 0) / s / 2, (m.y or 0) + (m.height or 0) / s / 2
  end
  local cx, cy = center(mon)
  local best, best_dist
  for _, other in ipairs(hl.get_monitors() or {}) do
    if other.name ~= mon.name then
      local ox, oy = center(other)
      local dx, dy = ox - cx, oy - cy
      local ok = (direction == "left" and dx < 0 and math.abs(dx) >= math.abs(dy))
        or (direction == "right" and dx > 0 and math.abs(dx) >= math.abs(dy))
        or (direction == "up" and dy < 0 and math.abs(dy) > math.abs(dx))
        or (direction == "down" and dy > 0 and math.abs(dy) > math.abs(dx))
      local dist = dx * dx + dy * dy
      if ok and (not best or dist < best_dist) then
        best, best_dist = other, dist
      end
    end
  end
  return best
end

-- The grid --------------------------------------------------------------------

-- Window count of every existing workspace in `slot`: grid[row][col].
-- Workspaces count for their own slot wherever they currently are.
local function grid_for(slot)
  local grid = {}
  for _, ws in ipairs(hl.get_workspaces() or {}) do
    if not ws.special and ws.id then
      local s, r, c = decode(ws.id)
      if s == slot then
        grid[r] = grid[r] or {}
        grid[r][c] = ws.windows or 0
      end
    end
  end
  return grid
end

local function cell_used(grid, r, c)
  return ((grid[r] or {})[c] or 0) > 0
end

local function row_used(grid, r)
  for _, n in pairs(grid[r] or {}) do
    if n > 0 then
      return true
    end
  end
  return false
end

-- The column each row was last shown in, so going up and down returns to it.
local last_col = {}

local function remember(id)
  local s, r, c = decode(id)
  if s then
    last_col[s] = last_col[s] or {}
    last_col[s][r] = c
  end
end

-- Column to show when arriving in row r: the one last shown there if it
-- still has windows, else the column with windows nearest to it. An empty
-- row opens at column 1.
local function landing_col(slot, grid, r)
  if not row_used(grid, r) then
    return 1
  end
  local remembered = math.min((last_col[slot] or {})[r] or 1, COLS)
  for dist = 0, COLS do
    if remembered - dist >= 1 and cell_used(grid, r, remembered - dist) then
      return remembered - dist
    end
    if remembered + dist <= COLS and cell_used(grid, r, remembered + dist) then
      return remembered + dist
    end
  end
  return 1
end

-- One step along a line of `max` workspaces from position `cur`, where used(i)
-- says whether workspace i has windows. Returns nil to stay put. Never wraps.
local function step(cur, delta, max, used)
  if not cur then
    return 1
  end
  if delta > 0 then
    if SKIP_EMPTY then
      for i = cur + 1, max do
        if used(i) then
          return i
        end
      end
    end
    -- Past the last used workspace there is exactly one empty one.
    local last = 0
    for i = max, 1, -1 do
      if used(i) then
        last = i
        break
      end
    end
    local limit = math.min(max, last + 1)
    if SKIP_EMPTY then
      return (limit > cur) and limit or nil
    end
    return (cur < limit) and (cur + 1) or nil
  end
  if cur <= 1 then
    return nil
  end
  if SKIP_EMPTY then
    for i = cur - 1, 1, -1 do
      if used(i) then
        return i
      end
    end
    return 1
  end
  return cur - 1
end

-- Where `mon` is: its slot, and the row and column of its active workspace
-- (nil row/column when that workspace is not one of this monitor's).
local function position(mon)
  local slot = slot_of(mon)
  if not slot then
    return nil
  end
  local active = hl.get_active_workspace(mon.name)
  local s, r, c = decode(active and active.id)
  if s ~= slot then
    return slot, nil, nil
  end
  return slot, r, c
end

-- Workspace id one row up (delta -1) or down (+1) on `mon`, or nil.
local function row_target(mon, delta)
  local slot, r = position(mon)
  if not slot then
    return nil
  end
  local grid = grid_for(slot)
  local tr = step(r, delta, ROWS, function(i)
    return row_used(grid, i)
  end)
  if not tr or tr == r then
    return nil
  end
  return make_id(slot, tr, landing_col(slot, grid, tr))
end

-- Workspace id one column left (delta -1) or right (+1) on `mon`, or nil.
local function col_target(mon, delta)
  local slot, r, c = position(mon)
  if not slot then
    return nil
  end
  if not r then
    return make_id(slot, 1, 1)
  end
  local grid = grid_for(slot)
  local tc = step(c, delta, COLS, function(i)
    return cell_used(grid, r, i)
  end)
  if not tc or tc == c then
    return nil
  end
  return make_id(slot, r, tc)
end

-- Workspace id of row n on `mon` (its remembered column).
local function row_id(mon, n)
  local slot, r = position(mon)
  if not slot or n < 1 or n > ROWS or n == r then
    return nil
  end
  return make_id(slot, n, landing_col(slot, grid_for(slot), n))
end

-- Animation -------------------------------------------------------------------

-- Slide up/down for row moves and sideways for column moves. hl.animation
-- needs the whole spec, so the speed and curve come from niri_options.lua.
-- The In/Out leaves are set too: an animation preset that sets them itself
-- (KoolDots' default one does) would otherwise keep its own sideways slide.
-- hl.animation never raises: a curve it doesn't know is a config error
-- (a "Runtime error in lua" pop-up on every switch), so the spring always
-- exists, see define_spring.
local WORKSPACE_LEAVES = { "workspaces", "workspacesIn", "workspacesOut" }
local function set_style(kind)
  if anim_opts.enabled == false then
    return
  end
  for _, leaf in ipairs(WORKSPACE_LEAVES) do
    local spec = {
      leaf = leaf,
      enabled = true,
      speed = anim_opts.speed or 1,
      style = (kind == "horizontal") and (anim_opts.horizontal or "slide") or (anim_opts.vertical or "slidevert"),
    }
    if anim_opts.bezier then
      spec.bezier = anim_opts.bezier
    else
      spec.spring = anim_opts.spring or "spring_slow"
    end
    run(hl.animation, spec)
  end
end

-- The spring named in animation.spring comes from KoolDots' Spring-curves
-- animation preset; its other presets and its default animations don't
-- define it. Define it here with animation.fallback_spring: this runs before
-- user_animations.lua, so a preset that defines the same name still wins.
local function define_spring()
  local fs = anim_opts.fallback_spring
  if anim_opts.enabled == false or anim_opts.bezier or type(fs) ~= "table" or not hl.curve then
    return
  end
  run(hl.curve, anim_opts.spring or "spring_slow", {
    type = "spring",
    mass = tonumber(fs.mass) or 1,
    stiffness = tonumber(fs.stiffness) or 160,
    damping = tonumber(fs.damping or fs.dampening) or 24,
  })
end

-- Keeping workspaces on their own monitor -----------------------------------

local function send_home(ws, by_slot)
  local slot = decode(ws and ws.id)
  if not slot or not ws.monitor then
    return
  end
  by_slot = by_slot or select(2, monitor_slots())
  local home = by_slot[slot]
  if home and home.name ~= ws.monitor.name then
    local id = ws.id
    dispatch(function()
      return hl.dsp.workspace.move({ workspace = id, monitor = home.name })
    end)
  end
end

local rehoming = false
local function rehome_all()
  if rehoming then
    return
  end
  rehoming = true
  later(250, function()
    rehoming = false
  end)
  -- One slot table for the whole pass: moving workspaces must not change
  -- which monitor the next one belongs to.
  local _, by_slot = monitor_slots()
  for _, ws in ipairs(hl.get_workspaces() or {}) do
    if not ws.special and ws.id then
      send_home(ws, by_slot)
    end
  end
end

-- Switch to workspace `id`, first sending it home if it strayed.
local function go(id, kind)
  if not id then
    return
  end
  send_home(hl.get_workspace(id))
  set_style(kind)
  remember(id)
  dispatch(function()
    return hl.dsp.focus({ workspace = id })
  end)
end

-- Wheel lock ----------------------------------------------------------------
-- One flick = one workspace. After a wheel bind acts, further wheel events
-- are swallowed until COOLDOWN_MS has passed and the wheel has been still for
-- SETTLE_MS. Every swallowed event starts the stillness wait again, so a long
-- flick or a free-spinning wheel only moves one workspace.

local lock = { held = false, cooled = true, settled = true, gen = 0 }

local function maybe_unlock()
  if lock.cooled and lock.settled then
    lock.held = false
  end
end

local function wheel_event()
  lock.gen = lock.gen + 1
  local gen = lock.gen
  lock.settled = false
  later(SETTLE_MS, function()
    if gen == lock.gen then
      lock.settled = true
      maybe_unlock()
    end
  end)
end

local function with_scroll_lock(fn)
  return function()
    if lock.held then
      wheel_event()
      return
    end
    lock.held, lock.cooled = true, false
    later(COOLDOWN_MS, function()
      lock.cooled = true
      maybe_unlock()
    end)
    wheel_event()
    fn()
  end
end

-- Carrying a dragged window ---------------------------------------------------
-- Super + left button starts Hyprland's own drag. Hyprland ends any drag on
-- the next key press, so pressing Shift for Super+Shift+scroll drops the
-- window. The profile remembers which window is held until the button is
-- released, picks it up again and takes it to the workspace the wheel goes to.

local held = nil -- { address = "0x...", since = os.time() } while the button is down

local function contains(w, x, y)
  local at, size = w.at, w.size
  if type(at) ~= "table" or type(size) ~= "table" then
    return false
  end
  return x >= at.x and y >= at.y and x < at.x + size.x and y < at.y + size.y
end

-- The window under the cursor on the workspace shown on `mon`.
local function window_under_cursor(mon)
  local pos = hl.get_cursor_pos and hl.get_cursor_pos()
  local ws = mon and hl.get_active_workspace(mon.name)
  if not pos or not ws then
    return nil
  end
  local best
  for _, w in ipairs(hl.get_windows() or {}) do
    if w.mapped ~= false and not w.hidden and w.workspace and w.workspace.id == ws.id and contains(w, pos.x, pos.y) then
      -- Floating windows sit above tiled ones; among them the most recently
      -- focused is on top.
      local rank = (w.floating and 0 or 1000) + (tonumber(w.focus_history_id) or 999)
      if not best or rank < best.rank then
        best = { win = w, rank = rank }
      end
    end
  end
  return best and best.win
end

-- Before the wheel switches `mon` to workspace `id`: if a window is held,
-- pick it up again (when Hyprland dropped it) and send it to `id`.
local function carry_held(mon, id)
  if not held or not held.address or not id then
    return
  end
  if os.time() - held.since > 120 then
    -- Don't carry a window held this long around. It stays remembered: the
    -- button release clears it, and clearing it here would make that
    -- release count as a new press (held with the button up).
    return
  end
  local win = hl.get_window("address:" .. held.address)
  if not win or not win.workspace or not win.workspace.id or not win.monitor or win.monitor.name ~= mon.name then
    return
  end
  local under = window_under_cursor(mon)
  if under and under.address == held.address then
    -- Starts a drag of the window under the cursor; does nothing while
    -- Hyprland's drag is still going.
    run(function()
      hl.dispatch(hl.dsp.window.drag())
    end)
  end
  if win.workspace.id ~= id then
    local address = held.address
    dispatch(function()
      return hl.dsp.window.move({ workspace = id, follow = false, window = "address:" .. address })
    end)
  end
end

-- History and closing up ------------------------------------------------------

-- Workspaces each monitor showed, most recent first, by monitor name.
local history = {}

local function note_active(ws)
  local id = ws and ws.id
  local mon = ws and ws.monitor
  if not id or not mon or ws.special then
    return
  end
  local list = history[mon.name] or {}
  local out = { id }
  for _, old in ipairs(list) do
    if old ~= id and #out < 20 then
      out[#out + 1] = old
    end
  end
  history[mon.name] = out
end

-- Workspaces of an unplugged monitor, now rows on another one: guests[id] =
-- the slot, row and column they had, to send them back when it returns.
local guests = {}

-- Workspace `old` is now called `new`: keep the history pointing at it.
local function renumbered(old, new)
  for _, list in pairs(history) do
    for i, id in ipairs(list) do
      if id == old then
        list[i] = new
      end
    end
  end
  if guests[old] then
    guests[new], guests[old] = guests[old], nil
  end
end

local function has_windows(id)
  local ws = id and hl.get_workspace(id)
  return ws ~= nil and (ws.windows or 0) > 0
end

-- The workspace `mon` showed before, skipping `skip` and ones that are gone
-- or empty.
local function previous_on(mon_name, skip)
  for _, id in ipairs(history[mon_name] or {}) do
    if id ~= skip and has_windows(id) then
      local ws = hl.get_workspace(id)
      if not ws.monitor or ws.monitor.name == mon_name then
        return id
      end
    end
  end
end

-- The workspace with windows nearest to `id` in its slot, preferring the
-- ones above and to the left.
local function nearest_used(id)
  local slot, r0, c0 = decode(id)
  if not slot then
    return nil
  end
  local best, best_dist
  for r, cols in pairs(grid_for(slot)) do
    for c, n in pairs(cols) do
      if n > 0 and not (r == r0 and c == c0) then
        local dist = math.abs(r - r0) * 20 + math.abs(c - c0) * 2 + ((r > r0 or (r == r0 and c > c0)) and 1 or 0)
        if not best or dist < best_dist then
          best, best_dist = make_id(slot, r, c), dist
        end
      end
    end
  end
  return best
end

-- Slide style for a move between two workspaces.
local function kind_between(from, to)
  local _, r1 = decode(from)
  local _, r2 = decode(to)
  return (r1 and r2 and r1 == r2) and "horizontal" or "vertical"
end

-- The workspaces of `slot` that stay: those with windows and the one on
-- screen. present[row][col] = true.
local function present_cells(slot, mon)
  local present = {}
  local function add(id)
    local s, r, c = decode(id)
    if s == slot then
      present[r] = present[r] or {}
      present[r][c] = true
    end
  end
  for _, ws in ipairs(hl.get_workspaces() or {}) do
    if not ws.special and ws.id and (ws.windows or 0) > 0 then
      add(ws.id)
    end
  end
  local active = mon and hl.get_active_workspace(mon.name)
  add(active and active.id)
  return present
end

-- The renumbering that closes the gaps in `present`: every workspace moves
-- up and/or left, never down or right. Moves come in row-major order of the
-- old position, so each target is free when its turn comes.
local function compaction_plan(slot, present)
  local moves, row_map, col_maps = {}, {}, {}
  local i = 0
  for r = 1, ROWS do
    if present[r] then
      i = i + 1
      local r2 = COMPACT_ROWS and i or r
      row_map[r], col_maps[r] = r2, {}
      local j = 0
      for c = 1, COLS do
        if present[r][c] then
          j = j + 1
          local c2 = COMPACT_COLS and j or c
          col_maps[r][c] = c2
          if r2 ~= r or c2 ~= c then
            moves[#moves + 1] = { from = make_id(slot, r, c), to = make_id(slot, r2, c2), row = r2, col = c2 }
          end
        end
      end
    end
  end
  return moves, row_map, col_maps
end

-- A free id outside the grid (it ends in 0) to park an empty workspace on.
local function spare_id(id)
  local n = id * 10
  while n < 4e9 do
    if not hl.get_workspace(n) then
      return n
    end
    n = n * 10
  end
end

local function compact_slot(slot, mon)
  local moves, row_map, col_maps = compaction_plan(slot, present_cells(slot, mon))
  for i, m in ipairs(moves) do
    -- Each move assumes the ones before it happened: stop at the first that
    -- fails, and forget the remembered columns (they may point anywhere).
    local function stop(why)
      log("compaction: " .. why .. ", not moving " .. m.from)
      if i > 1 then
        last_col[slot] = nil
      end
      return i - 1
    end
    local blocker = hl.get_workspace(m.to)
    if blocker then
      if (blocker.windows or 0) > 0 then
        return stop(m.to .. " is in use")
      end
      -- An empty workspace Hyprland has not removed yet. An id ending in 0
      -- is outside the grid, and Hyprland removes it once it is empty.
      local stale, spare = m.to, spare_id(m.to)
      if not spare or not dispatch(function()
        return hl.dsp.workspace.change_id({ workspace = stale, id = spare })
      end) then
        return stop("could not clear " .. stale)
      end
    end
    if not dispatch(function()
      return hl.dsp.workspace.change_id({ workspace = m.from, id = m.to })
    end) then
      return stop("change_id to " .. m.to .. " failed")
    end
    dispatch(function()
      return hl.dsp.workspace.rename({ workspace = m.to, name = ws_name(slot, m.row, m.col) })
    end)
    renumbered(m.from, m.to)
  end
  if #moves > 0 and last_col[slot] then
    local moved = {}
    for r, c in pairs(last_col[slot]) do
      if row_map[r] then
        moved[row_map[r]] = col_maps[r][c] or c
      end
    end
    last_col[slot] = moved
  end
  return #moves
end

local function compact_all()
  if not COMPACT_ROWS and not COMPACT_COLS then
    return
  end
  local _, by_slot = monitor_slots()
  for slot, mon in pairs(by_slot) do
    run(compact_slot, slot, mon)
  end
end

-- Renumber workspace `from` to `to` (row, col of its own slot), clearing an
-- empty workspace Hyprland has not removed yet off `to` first. Returns true
-- when it moved.
local function renumber(from, to, row, col)
  local blocker = hl.get_workspace(to)
  if blocker then
    if (blocker.windows or 0) > 0 then
      return false
    end
    local spare = spare_id(to)
    if not spare or not dispatch(function()
      return hl.dsp.workspace.change_id({ workspace = to, id = spare })
    end) then
      return false
    end
  end
  if not dispatch(function()
    return hl.dsp.workspace.change_id({ workspace = from, id = to })
  end) then
    return false
  end
  dispatch(function()
    return hl.dsp.workspace.rename({ workspace = to, name = ws_name(decode(to), row, col) })
  end)
  renumbered(from, to)
  return true
end

-- The last row of `slot` with windows (0 when none).
local function last_used_row(slot)
  local grid = grid_for(slot)
  for r = ROWS, 1, -1 do
    if row_used(grid, r) then
      return r
    end
  end
  return 0
end

-- Bring workspaces that are outside a monitor's grid into it, as new rows
-- at the bottom (below the last one with windows), in their old order:
--   * foreign ids (adopt_foreign): ones with windows, and the one on screen;
--   * workspaces of a slot whose monitor is gone (unplugged = "move"); each
--     of their rows becomes one row here, columns kept, and they are
--     remembered in `guests` to go back later.
-- Hyprland keeps the workspace object through change_id, so windows, focus
-- and what is on screen stay as they are.
local adopting = false
local function adopt_all()
  if adopting or not (ADOPT_FOREIGN or MOVE_UNPLUGGED) then
    return 0
  end
  adopting = true
  local moved = 0
  run(function()
    local slots, by_slot = monitor_slots()
    for _, mon in ipairs(hl.get_monitors() or {}) do
      local slot = slots[mon.name]
      local active = hl.get_active_workspace(mon.name)
      local foreign, orphans = {}, {}
      for _, ws in ipairs(hl.get_workspaces() or {}) do
        if slot and not ws.special and ws.id and ws.id > 0 and ws.monitor and ws.monitor.name == mon.name then
          local s, r, c = decode(ws.id)
          local on_screen = active and active.id == ws.id
          if not s then
            if ADOPT_FOREIGN and ((ws.windows or 0) > 0 or on_screen) then
              foreign[#foreign + 1] = ws.id
            end
          elseif s ~= slot and not by_slot[s] and MOVE_UNPLUGGED then
            orphans[#orphans + 1] = { id = ws.id, slot = s, row = r, col = c }
          end
        end
      end
      table.sort(foreign)
      table.sort(orphans, function(a, b)
        return a.id < b.id
      end)
      local next_row = last_used_row(slot) + 1
      local row_of = {}         -- (orphan slot, row) -> row here
      for _, o in ipairs(orphans) do
        local key = o.slot .. ":" .. o.row
        if not row_of[key] then
          row_of[key] = next_row
          next_row = next_row + 1
        end
        local r = row_of[key]
        if r > ROWS then
          log("no free row on " .. mon.name .. " for workspace " .. o.id)
        elseif renumber(o.id, make_id(slot, r, o.col), r, o.col) then
          guests[make_id(slot, r, o.col)] = { slot = o.slot, row = o.row, col = o.col }
          moved = moved + 1
        end
      end
      for _, id in ipairs(foreign) do
        if next_row > ROWS then
          log("no free row on " .. mon.name .. " for workspace " .. id)
          break
        end
        if renumber(id, make_id(slot, next_row, 1), next_row, 1) then
          moved = moved + 1
          next_row = next_row + 1
        end
      end
    end
  end)
  adopting = false
  if moved > 0 then
    log("adopted " .. moved .. " workspace(s) into the grid")
  end
  return moved
end

-- Give every workspace in the grid its name. Workspaces made before this
-- engine version (or renamed by something else) keep their old name until
-- then; new ones get theirs from the workspace rules.
local function name_all()
  local renamed = 0
  for _, ws in ipairs(hl.get_workspaces() or {}) do
    local s, r, c = decode(ws.id)
    if s and not ws.special then
      local want = ws_name(s, r, c)
      if ws.name ~= want and dispatch(function()
        return hl.dsp.workspace.rename({ workspace = ws.id, name = want })
      end) then
        renamed = renamed + 1
      end
    end
  end
  return renamed
end

-- A monitor came back: send the workspaces it had before it was unplugged
-- back to it, at their old row and column when that is free, else below
-- its last row with windows.
local function return_guests()
  local _, by_slot = monitor_slots()
  local back = 0
  local ids = {}
  for id in pairs(guests) do
    ids[#ids + 1] = id
  end
  table.sort(ids)
  local next_row = {}
  for _, id in ipairs(ids) do
    local g = guests[id]
    if g and by_slot[g.slot] and hl.get_workspace(id) then
      local target = make_id(g.slot, g.row, g.col)
      local r, c = g.row, g.col
      if hl.get_workspace(target) and (hl.get_workspace(target).windows or 0) > 0 then
        next_row[g.slot] = math.max(next_row[g.slot] or 0, last_used_row(g.slot)) + 1
        r, c = next_row[g.slot], 1
        target = make_id(g.slot, r, c)
      end
      if r <= ROWS and renumber(id, target, r, c) then
        guests[target] = nil
        back = back + 1
      end
    elseif g and not hl.get_workspace(id) then
      guests[id] = nil          -- closed meanwhile
    end
  end
  return back
end

local compact_queued = false
local function queue_compact(ms)
  if compact_queued then
    return
  end
  compact_queued = true
  later(ms or 80, function()
    compact_queued = false
    compact_all()
  end)
end

-- A window closed. If that left the workspace on screen empty, go back to
-- the workspace this monitor showed before it (or the nearest one in use).
local function window_closed(win)
  local ok, ws, mon_name = pcall(function()
    local w = win.workspace
    if not w or w.special or not w.id then
      return nil
    end
    return w, win.monitor and win.monitor.name
  end)
  if not ok or not ws or not mon_name then
    queue_compact()
    return
  end
  later(60, function()
    -- Read the id now, from the workspace object: a closing up queued just
    -- before may have renumbered it in the meantime (change_id keeps the
    -- object), and the old id would no longer match the one on screen.
    local id = ws.id
    local active = hl.get_active_workspace(mon_name)
    if BACK_ON_EMPTY and id and active and active.id == id and not has_windows(id) then
      local back = previous_on(mon_name, id) or nearest_used(id)
      if back then
        go(back, kind_between(id, back))
      end
    end
    queue_compact()
  end)
end

-- Actions -------------------------------------------------------------------
-- Each entry builds the function a bind runs: ACTIONS[name](arg, entry, helper).

local function is_mouse(entry)
  return entry.key:match("^mouse_") ~= nil
end

local ACTIONS = {}

function ACTIONS.row_step(delta, entry)
  local from_mouse = is_mouse(entry)
  return function()
    local mon = acting_monitor(from_mouse)
    local id = mon and row_target(mon, delta)
    carry_held(mon, id)
    go(id, "vertical")
  end
end

function ACTIONS.col_step(delta, entry)
  local from_mouse = is_mouse(entry)
  return function()
    local mon = acting_monitor(from_mouse)
    local id = mon and col_target(mon, delta)
    carry_held(mon, id)
    go(id, "horizontal")
  end
end

function ACTIONS.workspace_row(n)
  return function()
    local mon = hl.get_active_monitor()
    go(mon and row_id(mon, n), "vertical")
  end
end

-- Alt+Tab: the workspace this monitor showed before. The profile keeps its
-- own history because closing up renumbers workspaces, which Hyprland's
-- previous-workspace memory does not follow.
function ACTIONS.workspace_previous()
  return function()
    local mon = hl.get_active_monitor()
    local cur = mon and hl.get_active_workspace(mon.name)
    local id = mon and previous_on(mon.name, cur and cur.id)
    if id then
      go(id, kind_between(cur and cur.id, id))
      return
    end
    dispatch(function()
      return hl.dsp.focus({ workspace = "previous_per_monitor" })
    end)
  end
end

-- Super + left button: Hyprland's drag. Calling the drag dispatcher makes
-- Hyprland call this bind again when the button goes up, which is how the
-- profile knows the window is no longer held.
function ACTIONS.drag_window()
  return function()
    if held then
      held = nil
      run(function()
        hl.dispatch(hl.dsp.window.drag())
      end)
      return
    end
    local mon = (hl.get_monitor_at_cursor and hl.get_monitor_at_cursor()) or hl.get_active_monitor()
    local win = window_under_cursor(mon)
    held = { address = win and win.address, since = os.time() }
    run(function()
      hl.dispatch(hl.dsp.window.drag())
    end)
  end
end

-- Move the focused window to `id`; follow = true switches there too. Window
-- moves always use the window's own monitor, never the one under the cursor.
local function move_window(id, follow, kind)
  if not id then
    return
  end
  send_home(hl.get_workspace(id))
  if follow then
    set_style(kind)
    remember(id)
  end
  dispatch(function()
    return hl.dsp.window.move({ workspace = id, follow = follow })
  end)
end

local function move_row(delta, follow)
  return function()
    if not hl.get_active_window() then
      return
    end
    local mon = window_monitor()
    move_window(mon and row_target(mon, delta), follow, "vertical")
  end
end

function ACTIONS.move_window_row(delta)
  return move_row(delta, true)
end

function ACTIONS.move_window_row_silent(delta)
  return move_row(delta, false)
end

function ACTIONS.move_window_col(delta)
  return function()
    if not hl.get_active_window() then
      return
    end
    local mon = window_monitor()
    move_window(mon and col_target(mon, delta), true, "horizontal")
  end
end

local function move_to_row(n, follow)
  return function()
    if not hl.get_active_window() then
      return
    end
    local mon = window_monitor()
    move_window(mon and row_id(mon, n), follow, "vertical")
  end
end

function ACTIONS.move_window_to_row(n)
  return move_to_row(n, true)
end

function ACTIONS.move_window_to_row_silent(n)
  return move_to_row(n, false)
end

-- Super+` (recent_window): the window used before this one on this monitor, wherever it
-- is on the monitor's grid. Pressing again comes back.
function ACTIONS.recent_window()
  return function()
    local mon = hl.get_active_monitor()
    if not mon then
      return
    end
    local active = hl.get_active_window()
    local best
    for _, w in ipairs(hl.get_windows() or {}) do
      local ws = w.workspace
      if w.mapped ~= false and not w.hidden and ws and not ws.special and w.monitor and w.monitor.name == mon.name
        and not (active and w.address == active.address) then
        local rank = tonumber(w.focus_history_id) or math.huge
        if not best or rank < best.rank then
          best = { win = w, rank = rank }
        end
      end
    end
    if not best then
      return
    end
    local _, r1 = decode(active and active.workspace and active.workspace.id)
    local _, r2 = decode(best.win.workspace.id)
    set_style((r1 and r2 and r1 ~= r2) and "vertical" or "horizontal")
    local address = best.win.address
    dispatch(function()
      return hl.dsp.focus({ window = "address:" .. address })
    end)
  end
end

function ACTIONS.layout(msg)
  return function()
    dispatch(function()
      return hl.dsp.layout(msg)
    end)
  end
end

local function resize_step(axis, step_size, sign)
  return function()
    local mon = hl.get_active_monitor()
    if not mon or not hl.get_active_window() then
      return
    end
    local scale = (mon.scale and mon.scale > 0) and mon.scale or 1
    local size = (axis == "x") and (mon.width or 0) or (mon.height or 0)
    local delta = math.floor(size / scale * step_size * sign + 0.5)
    dispatch(function()
      if axis == "x" then
        return hl.dsp.window.resize({ x = delta, y = 0, relative = true })
      end
      return hl.dsp.window.resize({ x = 0, y = delta, relative = true })
    end)
  end
end

function ACTIONS.window_width(sign)
  return resize_step("x", tiling_opts.width_step or 0.1, sign)
end

function ACTIONS.window_height(sign)
  return resize_step("y", tiling_opts.height_step or 0.1, sign)
end

function ACTIONS.move_window_dir(direction)
  return function()
    dispatch(function()
      return hl.dsp.window.move({ direction = direction })
    end)
  end
end

function ACTIONS.focus_monitor(direction)
  return function()
    dispatch(function()
      return hl.dsp.focus({ monitor = direction })
    end)
  end
end

function ACTIONS.move_window_monitor(direction)
  return function()
    dispatch(function()
      return hl.dsp.window.move({ monitor = direction, follow = true })
    end)
  end
end

-- Niri's move-workspace-to-monitor, without breaking the per-monitor ids:
-- the windows move to the empty row at the bottom of the other monitor.
function ACTIONS.move_workspace_monitor(direction)
  return function()
    local mon = hl.get_active_monitor()
    local target = mon and neighbor(mon, direction)
    local tslot = slot_of(target)
    local ws = mon and hl.get_active_workspace(mon.name)
    if not tslot or not ws or not ws.id then
      return
    end
    local windows = hl.get_workspace_windows(ws.id) or {}
    if #windows == 0 then
      return
    end
    local grid = grid_for(tslot)
    local last = 0
    for r = ROWS, 1, -1 do
      if row_used(grid, r) then
        last = r
        break
      end
    end
    local tid = make_id(tslot, math.min(last + 1, ROWS), 1)
    if cell_used(grid, math.min(last + 1, ROWS), 1) then
      local a = hl.get_active_workspace(target.name)
      tid = (a and a.id) or tid -- the bottom row is full: join what is on screen there
    end
    send_home(hl.get_workspace(tid))
    for _, w in ipairs(windows) do
      local address = w.address
      dispatch(function()
        return hl.dsp.window.move({ workspace = tid, follow = false, window = "address:" .. address })
      end)
    end
    go(tid, "vertical")
  end
end

function ACTIONS.exec(cmd, _, helper)
  return helper.exec_cmd(cmd)
end

-- The overview's launcher (niri-overview.sh beside this file): toggle, open,
-- close or start. It gets shell-hub's command from common_options.lua, for
-- the wallpaper behind the workspaces.
local function overview_cmd(what)
  local env = ""
  local ok, co = pcall(dofile, here .. "/common_options.lua")
  if ok and type(co) == "table" and type(co.shell_hub) == "string" and co.shell_hub ~= "" then
    env = "SHELLHUB=" .. co.shell_hub .. " "
  end
  return env .. shq(here .. "/niri-overview.sh") .. " " .. (what or "toggle")
end
M.overview_cmd = overview_cmd

function ACTIONS.overview(what, _, helper)
  return helper.exec_cmd(overview_cmd(what))
end

-- Wait until the keys are released, or the release wakes the monitors again
-- (misc.key_press_enables_dpms).
function ACTIONS.monitors_off()
  return function()
    later(500, function()
      hl.dispatch(hl.dsp.dpms({ action = "off" }))
    end)
  end
end

function ACTIONS.submap(name)
  return function()
    dispatch(function()
      return hl.dsp.submap(name)
    end)
  end
end

function ACTIONS.group_next()
  return function()
    dispatch(function()
      return hl.dsp.group.next()
    end)
  end
end

function ACTIONS.cycle_window()
  return function()
    local actions = rawget(_G, "KOOLDOTS_WINDOW_ACTIONS")
    if actions and actions.cycle_window then
      run(actions.cycle_window, "next")
    end
  end
end

-- Same as KoolDots' Super+Alt+S (scrolling layout only).
function ACTIONS.toggle_scroll_direction()
  return function()
    local cur = (hl.get_config and hl.get_config("scrolling.direction")) or "right"
    hl.config({ scrolling = { direction = (cur == "right") and "down" or "right" } })
  end
end

-- Wheel binds that change workspace or move a window get the wheel lock.
local LOCKED_ACTIONS = {
  row_step = true,
  col_step = true,
  move_window_row = true,
  move_window_row_silent = true,
  move_window_col = true,
}

-- Setup -----------------------------------------------------------------------

-- The monitor selector each slot's rules point at, so they are only redone
-- when that changes.
local ruled = {}

local function rules_for(slot, monitor)
  if ruled[slot] == monitor then
    return
  end
  ruled[slot] = monitor
  for r = 1, ROWS do
    for c = 1, COLS do
      run(hl.workspace_rule, {
        workspace = tostring(make_id(slot, r, c)),
        monitor = monitor,
        default = (r == 1 and c == 1),
        default_name = ws_name(slot, r, c),
      })
    end
  end
end

-- Monitors not in monitor_order, by connector name. hl.get_monitors() can be
-- empty on the very first load; the binds still work for them, only without
-- the names and the "open on this monitor" rule until a monitor is added or
-- the config reloads.
local function unlisted_rules()
  local ok, slots = pcall(monitor_slots)
  if ok then
    for name, slot in pairs(slots) do
      if slot > #MONITOR_ORDER then
        rules_for(slot, name)
      end
    end
  end
end

local function workspace_rules()
  -- monitor_order holds descriptions or connector names ("DP-1"): a rule
  -- needs "desc:" in front of a description only.
  local monitors = {}
  pcall(function()
    monitors = hl.get_monitors() or {}
  end)
  for slot, wanted in ipairs(MONITOR_ORDER) do
    if type(wanted) == "string" and wanted ~= "" then
      local selector = wanted:find("%s") and ("desc:" .. wanted) or wanted
      for _, mon in ipairs(monitors) do
        if mon.description == wanted then
          selector = "desc:" .. wanted
          break
        elseif mon.name == wanted then
          selector = wanted
        end
      end
      rules_for(slot, selector)
    end
  end
  unlisted_rules()
end

-- "SUPER CTRL SHIFT" and "SUPER SHIFT CTRL" are the same combo.
local function combo_key(mods, key)
  local parts = {}
  for word in tostring(mods):upper():gmatch("%S+") do
    parts[#parts + 1] = (word == "CONTROL") and "CTRL" or word
  end
  table.sort(parts)
  return table.concat(parts, " ") .. "+" .. key
end

-- Every Super wheel combo also gets a bind that swallows the event, so the
-- wheel never scrolls the window under the cursor while Super is held.
local function scroll_guard(helper, bound)
  if guard_opts.enabled == false then
    return
  end
  local keep = {}
  for _, combo in ipairs(guard_opts.keep or {}) do
    if type(combo) == "table" and type(combo[2]) == "string" then
      keep[combo_key(combo[1] or "", combo[2])] = true
    end
  end
  local extra = { "", " SHIFT", " CTRL", " ALT", " CTRL SHIFT", " SHIFT ALT", " CTRL ALT", " CTRL SHIFT ALT" }
  local swallow = function() end
  for _, suffix in ipairs(extra) do
    local mods = "SUPER" .. suffix
    for _, key in ipairs({ "mouse_up", "mouse_down", "mouse_left", "mouse_right" }) do
      local id = combo_key(mods, key)
      if not bound[id] and not keep[id] then
        -- Added beside whatever the shell has on the combo (Hyprland runs
        -- both), so a shell's own Super+wheel key keeps working. No
        -- description, so the 20-odd guards stay out of the keybind search.
        run(helper.bind, mods, key, swallow)
      end
    end
  end
end

local function subscribe()
  if not hl.on then
    return
  end
  local old = rawget(_G, "NIRI_WORKSPACE_EVENTS")
  for _, sub in ipairs(old or {}) do
    pcall(function()
      sub:remove()
    end)
  end
  local subs = {}
  local function on(event, fn)
    local ok, sub = pcall(hl.on, event, fn)
    if ok and sub then
      subs[#subs + 1] = sub
    end
  end
  on("workspace.active", function(ws)
    remember(ws and ws.id)
    note_active(ws)
    queue_compact()
  end)
  on("window.close", window_closed)
  on("window.move_to_workspace", function()
    queue_compact()
  end)
  on("workspace.removed", function()
    queue_compact()
  end)
  on("workspace.move_to_monitor", function()
    later(50, rehome_all)
  end)
  on("workspace.created", function(ws)
    -- a foreign number (a script's `workspace 5`): give it a row
    if ADOPT_FOREIGN and ws and not ws.special and ws.id and ws.id > 0 and not decode(ws.id) then
      later(100, function()
        if adopt_all() > 0 then
          queue_compact()
        end
      end)
    end
  end)
  on("monitor.added", function()
    later(1000, function()
      unlisted_rules()
      if MOVE_UNPLUGGED and return_guests() > 0 then
        queue_compact()
      end
      rehome_all()
    end)
  end)
  on("monitor.removed", function()
    -- Hyprland has moved its workspaces to another monitor by now
    later(500, function()
      if adopt_all() > 0 then
        queue_compact()
      end
    end)
  end)
  NIRI_WORKSPACE_EVENTS = subs
end

-- After a config reload: start the history with what each monitor shows
-- now and showed last.
local function seed_history()
  for _, mon in ipairs(hl.get_monitors() or {}) do
    run(function()
      if hl.get_last_workspace then
        note_active(hl.get_last_workspace(mon.name))
      end
      note_active(hl.get_active_workspace(mon.name))
    end)
  end
end

-- Hyprland's open/close fade on the overview layer (overview.layer_fade).
local function overview_layer()
  if (options.overview or {}).layer_fade == false and hl.layer_rule then
    run(hl.layer_rule, { name = "niri-overview-no-fade", match = { namespace = "quickshell:niri-overview" }, no_anim = true })
  end
end

-- { mods, key } as written in remove / unbind_only.
local function valid_combo(combo)
  return type(combo) == "table" and type(combo[1]) == "string" and type(combo[2]) == "string" and combo[2] ~= ""
end

-- A bind's feature is on (the overview also needs the workspaces).
local function feature_on(entry)
  local f = entry.feature or "workspaces"
  return feature(f) and (f ~= "overview" or feature("workspaces"))
end

-- Bind a list of entries through helper; `only` filters them. Every entry on
-- its own: one bad entry (the settings center writes these tables) must not
-- cost the binds after it. Returns the combos bound.
local function bind_entries(helper, entries, only)
  local bound = {}
  for i, entry in ipairs(entries or {}) do
    if type(entry) ~= "table" or type(entry.mods) ~= "string" or type(entry.key) ~= "string" or entry.key == "" then
      log("bind " .. i .. " has no mods or key, skipped")
    elseif entry.disabled then
      -- turned off in the settings center (shell-hub): leave the key alone
    elseif only and not only(entry) then
      -- its feature is off
    elseif not ACTIONS[entry.action] then
      log("unknown action '" .. tostring(entry.action) .. "' for " .. entry.mods .. " + " .. entry.key)
    else
      local ok, fn = pcall(ACTIONS[entry.action], entry.arg, entry, helper)
      if ok and fn then
        if is_mouse(entry) and LOCKED_ACTIONS[entry.action] then
          fn = with_scroll_lock(fn)
        end
        local bind_opts = { description = entry.desc }
        for k, v in pairs(type(entry.opts) == "table" and entry.opts or {}) do
          bind_opts[k] = v
        end
        run(helper.unbind, entry.mods, entry.key)
        if run(helper.bind, entry.mods, entry.key, fn, bind_opts) then
          bound[combo_key(entry.mods, entry.key)] = true
        end
      else
        log("could not build " .. entry.mods .. " + " .. entry.key .. ": " .. tostring(fn))
      end
    end
  end
  return bound
end

-- While the overview is open (overview.submap), the overview enters this
-- submap: none of the desktop's binds fire, so Super+drag and Super+scroll
-- reach the overview instead of moving the real windows behind it. The
-- overview leaves it when it closes; Super+Tab and Escape here close it
-- and leave too, so a crashed overview can never trap the keyboard.
-- overview.close_window_keys close the window under the cursor in the
-- overview (it knows which thumbnail that is).
-- The key that opens the overview (each bind with action "overview", Super+Tab
-- by default) closes it here too. hl.unbind takes a combo out of every submap,
-- so this runs after the desktop's binds; `only` = the combos to bind again
-- after bind_entries unbound them (nil = all), since a second define_submap
-- adds to the submap rather than replacing it.
local function overview_submap(helper, only)
  local ov = options.overview or {}
  if ov.submap == false then
    return
  end
  local close = overview_cmd("close")
  local close_hovered = "qs ipc -p " .. shq(here .. "/niri-overview") .. " call overview closeHovered"
  local close_keys, seen = {}, {}
  local function add(mods, key)
    local id = combo_key(mods, key)
    if not seen[id] and (not only or only[id]) then
      seen[id] = true
      close_keys[#close_keys + 1] = { mods, key }
    end
  end
  for _, entry in ipairs(options.binds or {}) do
    if type(entry) == "table" and entry.action == "overview" and not entry.disabled
      and type(entry.mods) == "string" and type(entry.key) == "string" and entry.key ~= "" then
      add(entry.mods, entry.key)
    end
  end
  add("", "Escape")
  add("SUPER", "Escape")
  local hovered_keys = {}
  for _, combo in ipairs(ov.close_window_keys or {}) do
    if type(combo) == "table" and combo[1] and combo[2] and (not only or only[combo_key(combo[1], combo[2])]) then
      hovered_keys[#hovered_keys + 1] = combo
    end
  end
  if #close_keys == 0 and #hovered_keys == 0 then
    return
  end
  run(hl.define_submap, "niri-overview", function()
    for _, combo in ipairs(close_keys) do
      helper.bind(combo[1], combo[2], function()
        hl.dispatch(hl.dsp.submap("reset"))
        hl.dispatch(hl.dsp.exec_cmd(close))
      end, { description = "Close the overview" })
    end
    for _, combo in ipairs(hovered_keys) do
      helper.bind(combo[1], combo[2], function()
        hl.dispatch(hl.dsp.exec_cmd(close_hovered))
      end, { description = "Overview: close the window under the cursor" })
    end
  end)
end

-- Hyprland options the features need: bind behavior for the workspace wheel,
-- the scrolling layout for columns.
local function feature_config()
  local conf = {}
  if feature("workspaces") then
    local b = options.bind_behavior or {}
    conf.binds = {
      scroll_event_delay = b.scroll_event_delay,
      workspace_back_and_forth = b.workspace_back_and_forth,
      allow_workspace_cycles = b.allow_workspace_cycles,
    }
    conf.animations = { workspace_wraparound = false }
  end
  if feature("columns") then
    local s = options.scrolling or {}
    conf.general = { layout = "scrolling" }
    conf.scrolling = {
      column_width = s.column_width,
      explicit_column_widths = s.explicit_column_widths,
      focus_fit_method = s.focus_fit_method,
      follow_focus = s.follow_focus,
      fullscreen_on_one_column = s.fullscreen_on_one_column,
      wrap_focus = s.wrap_focus,
      wrap_swapcol = s.wrap_swapcol,
    }
  end
  for section, values in pairs(conf) do
    run(hl.config, { [section] = values })
  end
end

-- Binds made while this is true belong to shell-hub's global layer, not the
-- shell (shell-hub's keybind reader leaves them out of the shell's own).
local function as_global(fn)
  SHELLHUB_GLOBAL_BINDING = true
  local ok, err = pcall(fn)
  SHELLHUB_GLOBAL_BINDING = false
  if not ok then
    log(err)
  end
end

local global_helper

-- The global layer: every feature that is on, over the running shell.
function M.setup(helper)
  global_helper = helper
  as_global(function()
    feature_config()
    if feature("workspaces") then
      define_spring()
      workspace_rules()
      -- After the whole config has loaded: a shell can define the spring
      -- (KoolDots' user_animations.lua) after this runs, and hl.animation
      -- with an unknown spring records a config error instead of raising, so
      -- on a fresh login or a switch from another profile the style failed.
      if hl.timer then
        hl.timer(function() set_style("vertical") end, { timeout = 1, type = "oneshot" })
      else
        set_style("vertical")
      end
      subscribe()
      seed_history()
      -- After a switch from another profile its windows are still on its
      -- workspace numbers; give them rows once the config has loaded.
      later(300, function()
        if adopt_all() > 0 then
          queue_compact()
        end
        name_all()
      end)
      for _, combo in ipairs(options.unbind_with_workspaces or {}) do
        if valid_combo(combo) then
          run(helper.unbind, combo[1], combo[2])
        end
      end
    end
    if not feature("workspaces") then
      -- switched off: the handlers an earlier load left (if the Lua state
      -- outlives a reload) must not keep closing up workspaces
      for _, sub in ipairs(rawget(_G, "NIRI_WORKSPACE_EVENTS") or {}) do
        pcall(function() sub:remove() end)
      end
      NIRI_WORKSPACE_EVENTS = {}
    end
    local bound = bind_entries(helper, options.binds, feature_on)
    -- After the binds: their unbinds would take Super+Tab out of the submap.
    if feature("overview") and feature("workspaces") then
      overview_layer()
      overview_submap(helper)
    end
    if feature("touches") then
      scroll_guard(helper, bound)
    end
  end)
end

-- Once the session has started: the binds and options again, over what a
-- shell set from its own hyprland.start handlers.
function M.rebind()
  if not global_helper then
    return
  end
  as_global(function()
    feature_config()
    local bound = bind_entries(global_helper, options.binds, feature_on)
    -- Those unbinds took the same keys out of the overview's submap.
    if feature("overview") and feature("workspaces") then
      overview_submap(global_helper, bound)
    end
  end)
end

-- A profile's own keybinds with these actions (kooldots-niri): its binds,
-- the keys it takes away (remove, unbind_only), its window-size steps
-- (tiling) and a keyboard passthrough submap (passthrough_submap).
function M.setup_profile(helper, popts)
  popts = type(popts) == "table" and popts or {}
  if type(popts.tiling) == "table" then
    tiling_opts = popts.tiling
  end
  for _, list in ipairs({ popts.remove or {}, popts.unbind_only or {} }) do
    for _, combo in ipairs(list) do
      if valid_combo(combo) then
        run(helper.unbind, combo[1], combo[2])
      end
    end
  end
  bind_entries(helper, popts.binds)
  -- A keyboard passthrough submap a bind enters (Super+Escape, "Bind KB")
  -- also ends on Super+Escape, like Niri's toggle-keyboard-shortcuts-inhibit.
  local made = {}
  for _, entry in ipairs(popts.binds or {}) do
    local name = type(entry) == "table" and entry.action == "submap" and entry.arg
    if type(name) == "string" and name ~= "" and name ~= "reset" and not made[name] then
      made[name] = true
      run(hl.define_submap, name, function()
        helper.bind("SUPER", "Escape", hl.dsp.submap("reset"), { description = "Exit KB passthrough" })
      end)
    end
  end
end

M.feature = feature

-- For tests and the overview.
M.decode = decode
M.make_id = make_id
M.row_target = row_target
M.col_target = col_target
M.row_id = row_id
M.monitor_slots = monitor_slots
M.rehome_all = rehome_all
M.ACTIONS = ACTIONS -- hyprctl eval 'NIRI_WORKSPACES.ACTIONS.row_step(1, {key="x"})()'
M.compact_all = compact_all
M.adopt_all = adopt_all
M.name_all = name_all
M.ws_name = ws_name
M.return_guests = return_guests
M.guests = guests
M.compaction_plan = compaction_plan
M.present_cells = present_cells
M.window_closed = window_closed
M.note_active = note_active
M.history = history
M.later = later
M.held = function()
  return held
end
NIRI_WORKSPACES = M
return M
