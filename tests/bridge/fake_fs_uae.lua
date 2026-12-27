-- Stands in for FS-UAE when testing step_bridge.lua: runs the startup script
-- named by --uae_lua and calls its vsync hook for ever. Word $C00000 counts
-- frames, $C00002 holds the stick (fire 16, right 8, left 4, down 2, up 1),
-- $C00004 is 7 in every save state, $C00006 is 1 once the config is applied.
local mem = {}
local pending = nil
local BITS = {UP = 1, DOWN = 2, LEFT = 4, RIGHT = 8, FIRE_BUTTON = 16}
local held = {}

uae = {
  peek_u16 = function(a) return mem[a] or 0 end,
  write_u16 = function(a, v) mem[a] = v end,
  write_config = function(s)
    if string.match(s, "^statefile ") then
      -- FAKE_NO_RESTORE: an emulator that ignores the request.
      if not os.getenv("FAKE_NO_RESTORE") then pending = 2 end
    end
    if s == "cycle_exact false" then mem[0xC00006] = 1 end
    for name, v in string.gmatch(s, "JOY2_([%u_]+) ([01])") do held[name] = v == "1" end
    local bits = 0
    for name, bit in pairs(BITS) do if held[name] then bits = bits + bit end end
    mem[0xC00002] = bits
    return ""
  end,
}

for _, a in ipairs(arg) do
  local path = string.match(a, "^%-%-uae_lua=(.*)$")
  if path then dofile(path) end
end

while true do
  mem[0xC00000] = ((mem[0xC00000] or 0) + 1) % 65536
  if pending then
    pending = pending - 1
    if pending == 0 then
      mem = {[0xC00000] = 1000, [0xC00004] = 7}
      pending = nil
    end
  end
  on_uae_vsync()
end
