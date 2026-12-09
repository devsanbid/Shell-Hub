-- Prints the keybinds in a profile's options table as Markdown tables, one per
-- group, with the 1-9 rows collapsed. Usage: lua keybind_table.lua niri_options.lua
local o = dofile(arg[1])
local names = { ["code:10"]="1",["code:11"]="2",["code:12"]="3",["code:13"]="4",["code:14"]="5",["code:15"]="6",["code:16"]="7",["code:17"]="8",["code:18"]="9",
  mouse_down="scroll down", mouse_up="scroll up", mouse_left="scroll left", mouse_right="scroll right", bracketleft="[", bracketright="]", comma=",", period=".", minus="-", equal="=", slash="/" }
local order, groups = {}, {}
for _, b in ipairs(o.binds) do
  -- Turned off in the settings center: not bound, so not listed.
  if not b.disabled and b.key then
    local group = b.group or "other"
    if not groups[group] then groups[group] = {} order[#order+1] = group end
    local key = names[b.key] or b.key
    local mods = (b.mods or ""):gsub("SUPER","Super"):gsub("SHIFT","Shift"):gsub("CTRL","Ctrl"):gsub("ALT","Alt"):gsub(" ","+")
    table.insert(groups[group], { (mods ~= "" and mods .. "+" or "") .. key, b.desc or b.action or "" })
  end
end
for _, g in ipairs(order) do
  print("### " .. g) print("") print("| Keys | Action |") print("|---|---|")
  local seen = {}
  for _, r in ipairs(groups[g]) do
    local c, d = r[1], r[2]
    local base, n = c:match("^(.-%+)([1-9])$")
    if n and d:match(n) then
      local row = "| " .. base .. "1–9 | " .. d:gsub(n, "N", 1) .. " |"
      if not seen[row] then seen[row] = true print(row) end
    else print("| " .. c .. " | " .. d .. " |") end
  end
  print("")
end
