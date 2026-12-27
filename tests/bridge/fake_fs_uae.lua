-- Stands in for FS-UAE when testing step_bridge.lua: runs the startup script
-- named by --uae_lua and calls its vsync hook for ever. Word $C00000 counts
-- frames, $C00002 holds the stick (fire 16, right 8, left 4, down 2, up 1),
-- $C00004 is 7 in every save state, $C00006 is 1 once the config is applied.
-- The counter stops, as a frozen game would, if fast timing is set before frame
-- 1050; states restored at count 1000 so freeze unless the switch waits. A
-- state saved in fast timing (its file says "fast") may be switched at once.
local mem = {}
local pending = nil
local BITS = {UP = 1, DOWN = 2, LEFT = 4, RIGHT = 8, FIRE_BUTTON = 16}
local held = {}
local frozen = false
local from_fast = false
local state_file = nil

uae = {
  peek_u16 = function(a) return mem[a] or 0 end,
  write_u16 = function(a, v) mem[a] = v end,
  write_config = function(s)
    if string.match(s, "^statefile ") then
      -- FAKE_NO_RESTORE: an emulator that ignores the request.
      state_file = string.match(s, "^statefile (.+)$")
      local f = io.open(state_file, "r")
      if f and not os.getenv("FAKE_NO_RESTORE") then
        from_fast = f:read("*a") == "fast"
        pending = 2
      end
      if f then f:close() end
    end
    if s == "SPC_STATESAVE 1" then
      local f = assert(io.open(state_file, "w"))
      f:write(mem[0xC00006] == 1 and "fast" or "exact")
      f:close()
    end
    if string.match(s, "^cycle_exact false") then
      mem[0xC00006] = 1
      if mem[0xC00004] == 7 and mem[0xC00000] < 1050 and not from_fast then frozen = true end
    end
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
  if not frozen then mem[0xC00000] = ((mem[0xC00000] or 0) + 1) % 65536 end
  if pending then
    pending = pending - 1
    if pending == 0 then
      mem = {[0xC00000] = 1000, [0xC00004] = 7}
      pending = nil
      frozen = false
    end
  end
  on_uae_vsync()
end
