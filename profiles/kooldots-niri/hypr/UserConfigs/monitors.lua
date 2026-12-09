-- ==================================================
--  KoolDots (2026)
--  Project URL: https://github.com/LinuxBeginnings
--  License: GNU GPLv3
--  SPDX-License-Identifier: GPL-3.0-or-later
-- ==================================================

-- User monitor overrides for Lua workflow.
-- MonitorProfiles.sh writes selected Lua monitor profiles into this file.
-- Keep custom hl.monitor(...) entries here so upgrades preserve them.

-- Niri-style profile (from the Niri config): the three Acer 1440p panels at
-- 144 Hz, left to right, matched by description so they keep their place if
-- the cables are swapped. The sisel display stays off.
hl.monitor({
  output = "desc:Acer Technologies EDA270U P 14380D7CA3W01",
  mode = "2560x1440@144",
  position = "0x0",
  scale = "1",
})
hl.monitor({
  output = "desc:Acer Technologies EDA270U P 14380D7CD3W01",
  mode = "2560x1440@144",
  position = "2560x0",
  scale = "1",
})
hl.monitor({
  output = "desc:Acer Technologies EDA270U P 1443074363W01",
  mode = "2560x1440@144",
  position = "5120x0",
  scale = "1",
})
hl.monitor({
  output = "desc:sisel muhendislik EK1080T4KV2 0x00005445",
  disabled = true,
})
