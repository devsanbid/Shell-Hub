-- Runs shell-hub's Niri engine (common/niri.lua) against a fake Hyprland
-- (`hl`) with three monitors, the way a session does: kooldots-niri's own
-- keybinds first (setup_profile), then the global layer's features (setup).
-- Checks the targets of the scroll / Super+N / Super+Tab binds.
-- Usage: lua niri_mock.lua <common dir> <kooldots-niri UserConfigs dir>
-- (tests/test_niri.py runs it). Exits 1 if any check fails.
local common, profile = arg[1], arg[2]

-- A copy of the engine in a folder of its own, with the shipped options and
-- these three monitors in monitor_order.
local function engine_copy(edit)
  local tmp = os.tmpname()
  os.remove(tmp)
  assert(os.execute("mkdir -p '" .. tmp .. "'"))
  local src = assert(io.open(common .. "/niri.lua")):read("a")
  local f = assert(io.open(tmp .. "/niri.lua", "w")); f:write(src); f:close()
  f = assert(io.open(tmp .. "/niri_options.lua", "w"))
  f:write(string.format([[
local o = dofile(%q)
o.workspaces.monitor_order = {
  "Acer Technologies EDA270U P 14380D7CA3W01",
  "Acer Technologies EDA270U P 14380D7CD3W01",
  "Acer Technologies EDA270U P 1443074363W01",
}
%s
return o
]], common .. "/niri_options.lua", edit or ""))
  f:close()
  local M = dofile(tmp .. "/niri.lua")
  os.remove(tmp .. "/niri.lua"); os.remove(tmp .. "/niri_options.lua"); os.remove(tmp)
  return M, tmp
end
local binds, unbinds, rules, dispatched, timers, logs, anims = {}, {}, {}, {}, {}, {}, {}
local submaps, cur_submap = {}, nil
local curves, timer_opts, anim_leaves = {}, {}, {}
local real_print = print
print = function(...) logs[#logs + 1] = table.concat({ ... }, " ") end

local mons = {
  { name = "DP-1", description = "Acer Technologies EDA270U P 14380D7CA3W01", x = 0, y = 0, width = 2560, height = 1440, scale = 1 },
  { name = "DP-2", description = "Acer Technologies EDA270U P 14380D7CD3W01", x = 2560, y = 0, width = 2560, height = 1440, scale = 1 },
  { name = "HDMI-A-1", description = "Acer Technologies EDA270U P 1443074363W01", x = 5120, y = 0, width = 2560, height = 1440, scale = 1 },
}
local wss, wins = {}, {}
local state = { mon = mons[1], cursor = mons[1], active = {}, window = nil }
local function ws(id, mon, windows)
  local w = { id = id, monitor = mon, windows = windows, special = false }
  wss[#wss + 1] = w
  return w
end
local function find_ws(id)
  for _, w in ipairs(wss) do if w.id == id then return w end end
end
local function ns(prefix)
  return setmetatable({}, { __index = function(_, k) return function(a) return { prefix .. k, a } end end })
end
hl = {
  get_monitors = function() return mons end,
  get_active_monitor = function() return state.mon end,
  get_monitor_at_cursor = function() return state.cursor end,
  get_workspaces = function() return wss end,
  get_workspace = function(id) return find_ws(tonumber(id)) end,
  get_active_workspace = function(name) return state.active[name or state.mon.name] end,
  get_active_window = function() return state.window end,
  get_windows = function() return wins end,
  get_workspace_windows = function(id)
    local out = {}
    for _, w in ipairs(wins) do if w.workspace and w.workspace.id == id then out[#out + 1] = w end end
    return out
  end,
  get_config = function() return "dwindle" end,
  workspace_rule = function(r) rules[#rules + 1] = r end,
  dispatch = function(d)
    dispatched[#dispatched + 1] = d
    if type(d) == "table" and d[1] == "workspace.change_id" then -- renumbering takes effect at once
      -- Like Hyprland: a taken id is refused with a result table, no error.
      if find_ws(d[2].id) then return { ok = false, error = "ID is taken" } end
      local w = find_ws(d[2].workspace)
      if w then w.id = d[2].id end
    end
  end,
  timer = function(fn, opts) timers[#timers + 1] = fn; timer_opts[#timer_opts + 1] = opts end,
  curve = function(name, spec) curves[name] = spec end,
  -- Binds made inside a submap go to submaps[name], not the global table.
  define_submap = function(name, fn)
    cur_submap = name
    submaps[name] = submaps[name] or {}
    fn()
    cur_submap = nil
  end,
  config = function() end,
  animation = function(spec) anims[#anims + 1] = spec.style; anim_leaves[spec.leaf] = spec.style end,
  on = function() return { remove = function() end } end,
  dsp = setmetatable({ window = ns("window."), workspace = ns("workspace."), group = ns("group.") },
    { __index = function(_, k) return function(a) return { k, a } end end }),
}
local helper = {
  bind = function(m, k, fn, o)
    local t = cur_submap and submaps[cur_submap] or binds
    local key = m .. "+" .. k
    -- n: how many binds the combo has there (Hyprland keeps every one).
    t[key] = { fn = fn, o = o, n = (t[key] and t[key].n or 0) + 1 }
  end,
  -- Like Hyprland's hl.unbind: the combo goes from every submap too.
  unbind = function(m, k)
    local key = m .. "+" .. k
    unbinds[#unbinds + 1] = key
    binds[key] = nil
    for _, t in pairs(submaps) do t[key] = nil end
  end,
  exec_cmd = function(c) return { "exec", c } end,
}

local M, engine_dir = engine_copy()
M.setup_profile(helper, dofile(profile .. "/niri_options.lua"))
M.setup(helper)

local failures, checks = 0, 0
local function check(label, got, want)
  checks = checks + 1
  local ok = tostring(got) == tostring(want)
  if not ok then failures = failures + 1 end
  real_print(string.format("%-4s %-52s got %-12s want %s", ok and "ok" or "FAIL", label, tostring(got), tostring(want)))
end

local function press(k)
  dispatched, anims = {}, {}
  assert(binds[k], "no bind " .. k)
  binds[k].fn()
  for _, t in ipairs(timers) do t() end
  timers = {}
end
-- The workspace the last focus / move went to.
local function target()
  for i = #dispatched, 1, -1 do
    local d = dispatched[i]
    if (d[1] == "focus" or d[1] == "window.move") and d[2] and d[2].workspace then return d[2].workspace end
  end
end
local function focused_window()
  for _, d in ipairs(dispatched) do if d[1] == "focus" and d[2].window then return d[2].window end end
end
local function moved_home()
  for _, d in ipairs(dispatched) do if d[1] == "workspace.move" then return d[2].workspace .. "->" .. d[2].monitor end end
end
local function go_to(w) state.active[w.monitor.name] = w end

-- Setup facts.
local count = 0
for _ in pairs(binds) do count = count + 1 end
local unknown = 0
for _, l in ipairs(logs) do if l:find("unknown action") or l:find("could not build") then unknown = unknown + 1; real_print("  log: " .. l) end end
check("unknown or broken binds", unknown, 0)
check("workspace rules (3 monitors x 9 x 9)", #rules, 243)
check("first rule", rules[1].workspace .. " " .. rules[1].monitor .. " " .. rules[1].default_name, "111 desc:Acer Technologies EDA270U P 14380D7CA3W01 1")
check("name of row 2 column 3", rules[12].workspace .. "=" .. rules[12].default_name, "123=2-3")
check("guard: Super+Alt+Shift+wheel swallowed", binds["SUPER SHIFT ALT+mouse_up"] ~= nil, true)
check("guard: Super+Alt+wheel left to KoolDots zoom", binds["SUPER ALT+mouse_up"] == nil, true)
check("guard: Super+Shift+tilt swallowed", binds["SUPER SHIFT+mouse_left"] ~= nil, true)
check("cooldown timer on wheel binds", binds["SUPER+mouse_down"] ~= nil, true)

-- DP-1: row 1 col 1 (2 windows), row 3 cols 1 and 2.
local d1, d2 = mons[1], mons[2]
local w111 = ws(111, d1, 2); local w131 = ws(131, d1, 1); local w132 = ws(132, d1, 1)
local w211 = ws(211, d2, 1)
go_to(w111); go_to(w211)

press("SUPER+mouse_down"); check("DP-1 at 1, scroll down (skip empty row 2)", target(), 131)
check("  slides vertically", anims[1], "slidevert")
go_to(w131)
press("SUPER SHIFT+mouse_down"); check("at 3, Shift+scroll down = right", target(), 132)
check("  slides sideways", anims[1], "slide")
go_to(w132)
press("SUPER SHIFT+mouse_down"); check("at 3-2, right (one empty past the last)", target(), 133)
local w133 = ws(133, d1, 0); go_to(w133)
press("SUPER SHIFT+mouse_down"); check("at empty 3-3, right = stays (no wrap)", target(), nil)
press("SUPER+mouse_down"); check("at 3-3, down = empty row 4", target(), 141)
go_to(w132)
press("SUPER+mouse_up"); check("at 3-2, up = row 1", target(), 111)
go_to(w111)
press("SUPER+mouse_up"); check("at row 1, up = stays (no wrap)", target(), nil)
press("SUPER SHIFT+mouse_up"); check("at column 1, left = stays (no wrap)", target(), nil)
press("SUPER+mouse_down"); check("down again returns to remembered column", target(), 132)
press("SUPER+code:12"); check("Super+3 = row 3, remembered column", target(), 132)
press("SUPER+code:10"); check("Super+1 while on row 1 = nothing", target(), nil)
local w141 = ws(141, d1, 0); go_to(w141)
press("SUPER+mouse_down"); check("at empty bottom row 4, down = stays", target(), nil)
press("SUPER+period"); check("Super+. at empty 4-1 = stays", target(), nil)

-- Isolation.
state.mon, state.cursor = d2, d2
local stray = ws(212, d1, 1) -- DP-2's workspace sitting on DP-1
press("SUPER SHIFT+mouse_down"); check("DP-2 right goes to its own 1-2", target(), 212)
check("  stray 212 is sent home first", moved_home(), "212->DP-2")
stray.monitor = d2
state.cursor = d1 -- cursor on DP-1, focused window on DP-2
state.window = { address = "0xaaa", monitor = d2, workspace = w211 }
press("SUPER CTRL+mouse_down"); check("move window uses the window's monitor", target(), 221)
press("SUPER+mouse_up"); check("wheel switch uses the monitor under the cursor", target(), 132)

-- Super+Tab: last window on this monitor only.
state.mon, state.cursor = d1, d1
wins = {
  { address = "0x1", focus_history_id = 0, mapped = true, monitor = d1, workspace = w111 },
  { address = "0x2", focus_history_id = 1, mapped = true, monitor = d2, workspace = w211 },
  { address = "0x3", focus_history_id = 2, mapped = true, monitor = d1, workspace = w132 },
  { address = "0x4", focus_history_id = 3, mapped = true, monitor = d1, workspace = { special = true } },
}
state.window = wins[1]
press("SUPER+grave"); check("Super+` skips other monitors", focused_window(), "address:0x3")
check("  slides vertically (row 1 -> row 3)", anims[1], "slidevert")

-- Move this workspace's windows to the monitor on the right.
state.window = wins[1]; go_to(w111)
press("SUPER SHIFT ALT+right"); check("workspace to DP-2 lands in its empty bottom row", target(), 221)

-- Helpers for the newer checks.
local function fire(k) -- a bind call without running the timers in between
  assert(binds[k], "no bind " .. k)
  binds[k].fn()
end
local function run_timers()
  local i = 1
  while timers[i] do timers[i](); i = i + 1 end
  timers = {}
end
local function find(kind)
  local out = {}
  for _, d in ipairs(dispatched) do if d[1] == kind then out[#out + 1] = d[2] or true end end
  return out
end
local function reset_world()
  wss, wins, dispatched, timers = {}, {}, {}, {}
  state.window = nil
  for _, m in ipairs(mons) do state.active[m.name] = nil end
end

-- Wheel lock: one flick = one workspace.
reset_world()
local a111 = ws(111, d1, 1); ws(121, d1, 1); ws(131, d1, 1)
go_to(a111); state.mon, state.cursor = d1, d1
fire("SUPER+mouse_down")
check("lock: first notch switches", #find("focus"), 1)
dispatched = {}
fire("SUPER+mouse_down"); fire("SUPER+mouse_down")
check("lock: more notches in the same flick do nothing", #find("focus"), 0)
run_timers(); dispatched = {}
fire("SUPER+mouse_down")
check("lock: after the wheel settles, the next notch works", #find("focus"), 1)
run_timers()

-- Closing up (Niri): DP-1 has windows on rows 1, 3 and 4 (3 with two columns,
-- 1-2 and 1-4 also used); row 2 and column 1-3 are empty.
reset_world()
local c111 = ws(111, d1, 1); ws(112, d1, 1); ws(114, d1, 1); ws(131, d1, 1); ws(133, d1, 1); ws(141, d1, 2)
go_to(c111)
local moves = M.compaction_plan(1, M.present_cells(1, d1))
local list = {}
for _, m in ipairs(moves) do list[#list + 1] = m.from .. ">" .. m.to end
check("compaction moves (row 2 gone, columns closed)", table.concat(list, " "), "114>113 131>121 133>122 141>131")
dispatched = {}
M.compact_all()
local ids, names = {}, {}
for _, d in ipairs(find("workspace.change_id")) do ids[#ids + 1] = d.workspace .. ">" .. d.id end
for _, d in ipairs(find("workspace.rename")) do names[#names + 1] = d.workspace .. "=" .. d.name end
check("compaction dispatches change_id in order", table.concat(ids, " "), "114>113 131>121 133>122 141>131")
check("  and renames", table.concat(names, " "), "113=1-3 121=2 122=2-2 131=3")
reset_world()
local e111 = ws(111, d1, 1); local e121 = ws(121, d1, 0); ws(131, d1, 1)
go_to(e121)
check("the empty workspace on screen is not closed up", #M.compaction_plan(1, M.present_cells(1, d1)), 0)
go_to(e111)
local m2 = M.compaction_plan(1, M.present_cells(1, d1))
check("once you leave it, the rows below move up", m2[1] and (m2[1].from .. ">" .. m2[1].to), "131>121")

-- Closing the last window on screen goes back to the previous workspace.
reset_world()
local b111 = ws(111, d1, 1); local b121 = ws(121, d1, 1); local b131 = ws(131, d1, 1)
for k in pairs(M.history) do M.history[k] = nil end
M.note_active(b131); M.note_active(b111); M.note_active(b121)
go_to(b121)
b121.windows = 0
dispatched = {}
M.window_closed({ workspace = b121, monitor = d1 })
run_timers()
check("closing the last window: back to the previous workspace", target(), 111)
reset_world()
local f111 = ws(111, d1, 1); local f121 = ws(121, d1, 2)
go_to(f121); f121.windows = 1
dispatched = {}
M.window_closed({ workspace = f121, monitor = d1 })
run_timers()
check("closing one of two windows: stays", target(), nil)

-- Alt+Tab uses the profile's history (survives renumbering).
reset_world()
local h111 = ws(111, d1, 1); local h131 = ws(131, d1, 1)
for k in pairs(M.history) do M.history[k] = nil end
M.note_active(h131); M.note_active(h111)
go_to(h111); state.mon = d1
press("ALT+Tab"); check("Alt+Tab: previous workspace on this monitor", target(), 131)

-- Dragging: Super + left button holds the window, Shift drops it (Hyprland),
-- Super+Shift+scroll picks it up again and takes it along.
reset_world()
local g111 = ws(111, d1, 1); ws(112, d1, 1)
go_to(g111); state.mon, state.cursor = d1, d1
wins = { { address = "0xd", mapped = true, floating = false, focus_history_id = 0, monitor = d1, workspace = g111,
  at = { x = 0, y = 0 }, size = { x = 2560, y = 1440 } } }
hl.get_cursor_pos = function() return { x = 100, y = 100 } end
hl.get_window = function(sel) for _, w in ipairs(wins) do if "address:" .. w.address == sel then return w end end end
dispatched = {}
fire("SUPER+mouse:272")
check("drag: Super+left button starts Hyprland's drag", #find("window.drag"), 1)
check("  and remembers the window", (M.held() or {}).address, "0xd")
dispatched = {}
fire("SUPER SHIFT+mouse_down")
local mv = find("window.move")[1]
check("drag: Shift+scroll picks the window up again", #find("window.drag"), 1)
check("  and takes it to the workspace on the right", mv and (mv.window .. "->" .. mv.workspace), "address:0xd->112")
check("  then switches there", target(), 112)
run_timers()
fire("SUPER+mouse:272") -- the release call
check("drag: button up forgets the window", M.held(), nil)
dispatched = {}
fire("SUPER+mouse_down")
check("no window held: scrolling moves no window", #find("window.move"), 0)
run_timers()

-- The overview's submap (overview.submap): only the keys that close it.
local ov = submaps["niri-overview"] or {}
local ov_keys = {}
for k in pairs(ov) do ov_keys[#ov_keys + 1] = k end
table.sort(ov_keys)
check("overview submap: only its own keys", table.concat(ov_keys, " "), "+Escape SUPER+Escape SUPER+Tab SUPER+W")
check("  the global Super+Tab still opens the overview", binds["SUPER+Tab"] and binds["SUPER+Tab"].fn[2] or "",
  "'" .. engine_dir .. "/niri-overview.sh' toggle")
dispatched = {}
if ov["SUPER+Tab"] then ov["SUPER+Tab"].fn() end
check("  Super+Tab in it leaves the submap",
  dispatched[1] and dispatched[1][1] .. " " .. tostring(dispatched[1][2]) or "", "submap reset")
check("  and closes the overview", dispatched[2] and tostring(dispatched[2][2]):match("niri%-overview%.sh' close$") ~= nil, true)
dispatched = {}
if ov["SUPER+W"] then ov["SUPER+W"].fn() end
check("  Super+W in it closes the window under the cursor",
  dispatched[1] and tostring(dispatched[1][2]) or "", "qs ipc -p '" .. engine_dir .. "/niri-overview' call overview closeHovered")
check("  and stays in the overview", #dispatched, 1)
-- The desktop's binds unbind Super+Tab first, which takes it out of the
-- submap too; it is bound there again after them, at setup and at Hyprland's
-- start (M.rebind), and only once.
local function ov_counts()
  local t = {}
  for k, v in pairs(submaps["niri-overview"] or {}) do t[#t + 1] = k .. "=" .. v.n end
  table.sort(t)
  return table.concat(t, " ")
end
check("  each close key bound once", ov_counts(), "+Escape=1 SUPER+Escape=1 SUPER+Tab=1 SUPER+W=1")
M.rebind()
check("after the start rebind: Super+Tab still closes it, each key once", ov_counts(),
  "+Escape=1 SUPER+Escape=1 SUPER+Tab=1 SUPER+W=1")
ov = submaps["niri-overview"] or {}

-- Animation: the spring exists whatever animation preset is active, and the
-- In/Out leaves follow too (KoolDots' default animations set them on their own).
check("fallback spring defined at setup", curves.spring_slow and (curves.spring_slow.type .. " " .. curves.spring_slow.stiffness), "spring 160")
reset_world()
local s111 = ws(111, d1, 1); ws(121, d1, 1)
go_to(s111); state.mon, state.cursor = d1, d1
anim_leaves = {}
press("SUPER+Page_Down")
check("a vertical move sets workspacesIn/Out too", tostring(anim_leaves.workspacesIn) .. " " .. tostring(anim_leaves.workspacesOut), "slidevert slidevert")

-- Timers: hl.timer refuses a timeout under 1 ms and never fires, which would
-- leave the wheel lock held for good with scroll_cooldown_ms = 0.
timer_opts = {}
M.later(0, function() end); M.later(-5, function() end); M.later(0.4, function() end)
local timers_ok = #timer_opts == 3
for _, o in ipairs(timer_opts) do
  if not (o.timeout >= 1 and o.timeout % 1 == 0) then timers_ok = false end
end
check("timers are never under 1 ms", timers_ok, true)
timers = {}

-- A closing up that runs between a window closing and the back-on-empty
-- check renumbers the workspace on screen; it must still go back.
reset_world()
for k in pairs(M.history) do M.history[k] = nil end
local r111 = ws(111, d1, 1); ws(121, d1, 0); local r131 = ws(131, d1, 0)
M.note_active(r111); M.note_active(r131)
go_to(r131); state.mon = d1
dispatched = {}
M.window_closed({ workspace = r131, monitor = d1 }) -- its last window closed
M.compact_all()                                     -- a closing up queued just before
check("the closed workspace was renumbered first", r131.id, 121)
run_timers()
check("  back to the previous workspace all the same", target(), 111)

-- Closing up stops at a step it can't do instead of renaming the wrong one.
reset_world()
local y111 = ws(111, d1, 1); ws(121, d1, 0); local y131 = ws(131, d1, 1); ws(141, d1, 1)
local spare = 1210
while spare < 4e9 do ws(spare, d1, 0); spare = spare * 10 end -- no free id to park 121 on
go_to(y111)
dispatched = {}
M.compact_all()
check("closing up stops when a stale workspace can't be parked", #find("workspace.change_id") .. " " .. #find("workspace.rename"), "0 0")
check("  and leaves the rows as they were", y131.id, 131)

-- Holding a window over two minutes: the wheel no longer takes it along, and
-- the button release still clears it (not counted as a new press).
reset_world()
local h1 = ws(111, d1, 1); ws(112, d1, 1)
go_to(h1); state.mon, state.cursor = d1, d1
wins = { { address = "0xe", mapped = true, floating = false, focus_history_id = 0, monitor = d1, workspace = h1,
  at = { x = 0, y = 0 }, size = { x = 2560, y = 1440 } } }
fire("SUPER+mouse:272")
M.held().since = os.time() - 200
dispatched = {}
fire("SUPER SHIFT+mouse_down")
check("a two-minute-old hold is not carried", #find("window.move"), 0)
run_timers()
fire("SUPER+mouse:272")
check("  and the release still clears it", M.held(), nil)

-- Monitors not in monitor_order keep their slot when others come and go.
reset_world()
local X = { name = "DP-3", description = "Other Monitor A", x = 7680, y = 0, width = 1920, height = 1080, scale = 1 }
local Y = { name = "DP-4", description = "Other Monitor B", x = 9600, y = 0, width = 1920, height = 1080, scale = 1 }
mons[4], mons[5] = X, Y
local sl = M.monitor_slots()
check("unlisted monitors: next free slots by x", sl["DP-3"] .. " " .. sl["DP-4"], "4 5")
check("  listed ones keep theirs", sl["DP-1"] .. " " .. sl["DP-2"] .. " " .. sl["HDMI-A-1"], "1 2 3")
local x411 = ws(411, X, 1); local y511 = ws(511, Y, 1); ws(512, Y, 1)
go_to(x411); go_to(y511)
local Z = { name = "HDMI-A-2", description = "Other Monitor C", x = -1920, y = 0, width = 1920, height = 1080, scale = 1 }
mons[6] = Z
sl = M.monitor_slots()
check("a monitor plugged in on the left takes a free slot", sl["DP-3"] .. " " .. sl["DP-4"] .. " " .. sl["HDMI-A-2"], "4 5 6")
mons[6] = nil
mons[4], mons[5] = Y, nil -- DP-3 unplugged: Hyprland moves its workspace over
x411.monitor = Y; state.active["DP-3"] = nil
sl = M.monitor_slots()
check("unplugging one keeps the other's slot", sl["DP-4"], 5)
dispatched = {}
M.rehome_all()
check("  and nothing is sent across", #find("workspace.move"), 0)
mons[4] = nil

-- A second copy of the module with edited options (as the settings center
-- might write them): connector names in monitor_order, a broken bind entry.
do
  rules, binds, logs = {}, {}, {}
  local M2 = engine_copy([[
o.workspaces.monitor_order = { "DP-1", "Some Monitor 123" }
table.insert(o.binds, 1, { mods = "SUPER", action = "exec", arg = "true", desc = "no key" })
table.insert(o.unbind_with_workspaces, 1, { "SUPER" })
]])
  local ok, err = pcall(M2.setup, helper)
  check("setup survives a broken bind entry", ok and binds["SUPER+Tab"] ~= nil, true)
  if not ok then real_print("  " .. tostring(err)) end
  local skipped = false
  for _, l in ipairs(logs) do if l:find("has no mods or key") then skipped = true end end
  check("  and logs it", skipped, true)
  local sel = {}
  for _, r in ipairs(rules) do
    if r.workspace == "111" or r.workspace == "211" then sel[#sel + 1] = r.monitor end
  end
  check("connector name in monitor_order: rule without desc:", table.concat(sel, " "), "DP-1 desc:Some Monitor 123")
end

-- Coming back from another profile: its workspace numbers (1, 2, 3 …) are
-- outside the grid. The ones with windows, and the one on screen, become new
-- rows at the bottom of their monitor's grid; an empty one off screen is left
-- for Hyprland to remove.
reset_world()
ws(111, d1, 1); ws(121, d1, 1)
local f1 = ws(1, d1, 2); local f3 = ws(3, d1, 1); local f5 = ws(5, d1, 0)
local f2 = ws(2, d2, 0)
go_to(f1); go_to(f2)
local adopted = M.adopt_all()
check("foreign: workspaces adopted", adopted, 3)
check("foreign: 1 (windows, on screen) -> row 3", f1.id, 131)
check("foreign: 3 (windows) -> row 4", f3.id, 141)
check("foreign: empty 5 off screen left alone", f5.id, 5)
check("foreign: DP-2's empty on-screen 2 -> its row 1", f2.id, 211)
local named = {}
for _, d in ipairs(find("workspace.rename")) do named[#named + 1] = d.workspace .. "=" .. d.name end
-- A monitor's names carry one invisible U+FEFF per slot after the first, so
-- Quickshell (which finds workspaces by name) can tell DP-1's "1" from DP-2's.
local MARK = "\239\187\191"
check("foreign: renamed to row names", table.concat(named, " "), "131=3 141=4 211=1" .. MARK)
check("foreign: a second pass does nothing", M.adopt_all(), 0)

-- Names: every grid workspace gets its slot's name once the config loads;
-- workspaces outside the grid and ones already named are left alone.
reset_world()
local n1 = ws(111, d1, 1); n1.name = "1"
local n2 = ws(211, d2, 1); n2.name = "1"
local n3 = ws(323, mons[3], 0); n3.name = "2-3"
local n4 = ws(221, d2, 1); n4.name = "2" .. MARK
local n5 = ws(7, d1, 1); n5.name = "7"
check("names: workspaces renamed", M.name_all(), 2)
named = {}
for _, d in ipairs(find("workspace.rename")) do named[#named + 1] = d.workspace .. "=" .. d.name end
check("names: one mark per slot after the first", table.concat(named, " "), "211=1" .. MARK .. " 323=2-3" .. MARK .. MARK)
local rule_name = {}
for _, r in ipairs(rules) do rule_name[r.workspace] = r.default_name end
check("names: rules name DP-2's row 1 with one mark", rule_name["211"], "1" .. MARK)
check("names: rules name HDMI-A-1's 2-3 with two marks", rule_name["323"], "2-3" .. MARK .. MARK)

-- Unplugging a monitor (unplugged = "move", like Niri): Hyprland moves its
-- workspaces to another monitor; they become rows there, columns kept, and go
-- back when it is plugged in again.
reset_world()
for k in pairs(M.guests) do M.guests[k] = nil end
local hdmi = mons[3]
ws(111, d1, 1)
local u311 = ws(311, hdmi, 1); local u321 = ws(321, hdmi, 1); local u322 = ws(322, hdmi, 1)
table.remove(mons, 3)
for _, w in ipairs({ u311, u321, u322 }) do w.monitor = d1 end
go_to(wss[1])
check("unplug: workspaces moved in", M.adopt_all(), 3)
check("unplug: ids on DP-1", u311.id .. " " .. u321.id .. " " .. u322.id, "121 131 132")
check("unplug: scrolling down from row 1 reaches them", M.row_target(d1, 1), 121)
-- the window on the first one closes; closing up moves the others up
for i, w in ipairs(wss) do if w == u311 then table.remove(wss, i) break end end
M.compact_all()
check("unplug: closed up while away", u321.id .. " " .. u322.id, "121 122")
table.insert(mons, hdmi)
check("replug: sent back", M.return_guests(), 2)
check("replug: old row and columns", u321.id .. " " .. u322.id, "321 322")
check("replug: nothing left to send", M.return_guests(), 0)

-- The switches (features in niri_options.lua, the settings center's Niri page).
-- Binds made by the global part are marked as shell-hub's, not the shell's.
local global_made, profile_made = 0, 0
local real_bind = helper.bind
helper.bind = function(...)
  if SHELLHUB_GLOBAL_BINDING then global_made = global_made + 1 else profile_made = profile_made + 1 end
  return real_bind(...)
end
reset_world()
rules, binds, unbinds, submaps = {}, {}, {}, {}
local P = engine_copy()
P.setup_profile(helper, dofile(profile .. "/niri_options.lua"))
local after_profile = global_made
P.setup(helper)
check("profile binds are the shell's", after_profile == 0 and profile_made > 40, true)
check("feature binds are shell-hub's", global_made > 60, true)
helper.bind = real_bind

local function with_features(f)
  rules, binds, unbinds, submaps, logs = {}, {}, {}, {}, {}
  local edit = ""
  for k, v in pairs(f) do edit = edit .. ("o.features.%s = %s\n"):format(k, tostring(v)) end
  local F = engine_copy(edit)
  F.setup(helper)
  return F
end
with_features({ workspaces = false })
check("workspaces off: no workspace rules", #rules, 0)
check("  no Super+1, Super+scroll only the wheel guard's",
  binds["SUPER+code:10"] == nil and binds["SUPER+mouse_down"] ~= nil and binds["SUPER+mouse_down"].o == nil, true)
check("  and no overview without them", binds["SUPER+Tab"] == nil and submaps["niri-overview"] == nil, true)
check("  Super+0 left to the shell", (function()
  for _, u in ipairs(unbinds) do if u == "SUPER+code:19" then return false end end
  return true
end)(), true)
check("  dragging still on (touches)", binds["SUPER+mouse:272"] ~= nil, true)
with_features({ overview = false })
check("overview off: no Super+Tab", binds["SUPER+Tab"] == nil and submaps["niri-overview"] == nil, true)
check("  workspaces still on", binds["SUPER+mouse_down"] ~= nil and #rules == 243, true)
with_features({ touches = false })
check("touches off: no dragging, no wheel guard",
  binds["SUPER+mouse:272"] == nil and binds["SUPER SHIFT ALT+mouse_up"] == nil, true)
local T = with_features({ touches = false })
reset_world()
local hd = table.remove(mons, 3)
ws(111, d1, 1)
local k311 = ws(311, d1, 1)
go_to(wss[1])
T.adopt_all()
check("  an unplugged monitor's workspaces stay put", k311.id, 311)
table.insert(mons, hd)
local function layout_msg(k)
  if not binds[k] then return "" end
  dispatched = {}
  binds[k].fn()
  for _, d in ipairs(dispatched) do if d[1] == "layout" then return d[2] end end
  return "?"
end
with_features({ columns = true })
check("columns on: Super+Minus narrows the column", layout_msg("SUPER+minus"), "colresize -0.1")
check("  Super+Y steps the preset widths", layout_msg("SUPER+Y"), "colresize +conf")
with_features({})
check("columns off (default): Super+Minus left to the profile", binds["SUPER+minus"] == nil, true)

real_print(string.format("%d checks, %d failed, %d binds", checks, failures, count))
os.exit(failures == 0 and 0 or 1)
