-- sensi_bridge.lua: per-frame RAM sampling and joystick control for FS-UAE 3.1.66
-- built with the tetracorp Lua patch (Lua 5.2).
--
-- SPDX-License-Identifier: GPL-2.0-or-later
-- Runs inside FS-UAE, so it is GPL-2.0 like the emulator (see emulator/README.md).
--
-- Why this file exists: the patch gives default.lua and every telnet shell
-- session their own Lua state, and they share no globals. The patch also runs
-- on_uae_vsync() in every state, shell states included. So the Python client
-- loads this file into its own shell state with dofile(): its commands and the
-- per-frame hook then share one `sensi` table. default.lua loads the same file
-- to print values to stdout.
--
-- Constraints of the patch: shell lines are at most 249 bytes, there is no
-- require(), and Lua 5.2 has no << or >> operators, so bytes are split with
-- arithmetic. Memory is read with uae.peek_u16, which has no side effects.

sensi = sensi or {}

sensi.VERSION = 1
-- UAE input event prefix for Amiga game port 1, where player 1's joystick
-- sits (inputevents.def: JOY2_* events are port 1).
sensi.port_prefix = sensi.port_prefix or "JOY2_"
sensi.HISTORY_MAX = 500 -- frames kept for drain(), 10 s at 50 Hz PAL

sensi.watch = {}        -- list of {name=, addr=, type=}
sensi.frame = 0         -- vsyncs seen by this Lua state since load
sensi.latest = nil      -- last sampled row (array of numbers, frame first)
sensi.history = {}      -- rows not yet drained
sensi.dropped = 0       -- rows lost because history was full
sensi.wanted = {0, 0, 0, 0, 0}   -- up, down, left, right, fire as 0/1
sensi.applied = {0, 0, 0, 0, 0}  -- what the emulator was last told
sensi.queue = {}        -- timed input steps: {u, d, l, r, f, frames}
sensi.queue_active = false
sensi.sampling = true

local INPUT_NAMES = {"UP", "DOWN", "LEFT", "RIGHT", "FIRE_BUTTON"}
local TYPES = {u8 = true, s8 = true, u16 = true, s16 = true, u32 = true, s32 = true}

local function floor_div(a, b)
  return math.floor(a / b)
end

local function peek16(addr)
  return uae.peek_u16(addr) or 0
end

-- Read one value. Words and longs must sit on even addresses (68000 rule).
function sensi.read(addr, kind)
  if kind == "u16" or kind == "s16" then
    local v = peek16(addr)
    if kind == "s16" and v >= 32768 then v = v - 65536 end
    return v
  elseif kind == "u32" or kind == "s32" then
    local v = peek16(addr) * 65536 + peek16(addr + 2)
    if kind == "s32" and v >= 2147483648 then v = v - 4294967296 end
    return v
  elseif kind == "u8" or kind == "s8" then
    local word
    local v
    if addr % 2 == 0 then
      word = peek16(addr)
      v = floor_div(word, 256)
    else
      word = peek16(addr - 1)
      v = word % 256
    end
    if kind == "s8" and v >= 128 then v = v - 256 end
    return v
  end
  error("unknown type " .. tostring(kind))
end

-- Parse the watch file written by sensi_player.bridge.watch: one
-- "name 0xADDR type" per line, # for comments. Returns the entry count.
function sensi.parse_watch(text)
  local entries = {}
  for line in string.gmatch(text, "[^\n]+") do
    local body = string.gsub(line, "#.*$", "")
    local name, addr, kind = string.match(body, "^%s*(%S+)%s+(%S+)%s+(%S+)%s*$")
    if name then
      local n = tonumber(addr)
      if n == nil then error("bad address on line: " .. line) end
      if not TYPES[kind] then error("bad type on line: " .. line) end
      entries[#entries + 1] = {name = name, addr = n, type = kind}
    end
  end
  return entries
end

function sensi.load_watch(path)
  local f, err = io.open(path, "r")
  if not f then error("cannot open watch file: " .. tostring(err)) end
  local text = f:read("*a")
  f:close()
  sensi.watch = sensi.parse_watch(text)
  sensi.history = {}
  sensi.dropped = 0
  sensi.latest = nil
  return #sensi.watch
end

-- Names in watch order, so Python can check it agrees on the column order.
function sensi.names()
  local out = {}
  for i, e in ipairs(sensi.watch) do out[i] = e.name end
  return table.concat(out, ",")
end

function sensi.sample()
  local row = {sensi.frame}
  for i, e in ipairs(sensi.watch) do
    row[i + 1] = sensi.read(e.addr, e.type)
  end
  return row
end

local function row_text(row)
  local parts = {}
  for i, v in ipairs(row) do parts[i] = string.format("%d", v) end
  return table.concat(parts, ",")
end

-- Latest row as "frame,v1,v2,...", or "" before the first frame.
function sensi.snapshot()
  if sensi.latest == nil then return "" end
  return row_text(sensi.latest)
end

-- All rows since the last drain, one per line, preceded by "dropped=N".
function sensi.drain()
  local lines = {"dropped=" .. sensi.dropped}
  for _, row in ipairs(sensi.history) do lines[#lines + 1] = row_text(row) end
  sensi.history = {}
  sensi.dropped = 0
  return table.concat(lines, "\n")
end

local function bit01(v)
  if v == 1 or v == true then return 1 end
  return 0
end

-- Hold these directions and fire until told otherwise. Cancels queued steps.
function sensi.set_input(u, d, l, r, f)
  sensi.queue = {}
  sensi.queue_active = false
  sensi.wanted = {bit01(u), bit01(d), bit01(l), bit01(r), bit01(f)}
  return "ok"
end

-- Append a step held for `frames` vsyncs; steps run back to back, then the
-- stick is released. Frame-exact, unlike timing presses over telnet.
function sensi.push(u, d, l, r, f, frames)
  local n = math.floor(tonumber(frames) or 0)
  if n < 1 then error("frames must be >= 1") end
  sensi.queue[#sensi.queue + 1] = {bit01(u), bit01(d), bit01(l), bit01(r), bit01(f), n}
  return #sensi.queue
end

function sensi.release()
  return sensi.set_input(0, 0, 0, 0, 0)
end

function sensi.busy()
  return #sensi.queue
end

local function next_wanted()
  local step = sensi.queue[1]
  if step == nil then
    if sensi.queue_active then
      -- The last queued step just ended: let go of the stick.
      sensi.wanted = {0, 0, 0, 0, 0}
      sensi.queue_active = false
    end
    return
  end
  sensi.queue_active = true
  sensi.wanted = {step[1], step[2], step[3], step[4], step[5]}
  step[6] = step[6] - 1
  if step[6] <= 0 then table.remove(sensi.queue, 1) end
end

-- Build one write_config line for inputs that changed, e.g.
-- "JOY2_UP 1 JOY2_FIRE_BUTTON 0". cfgfile_modify takes name/value pairs.
function sensi.input_command(wanted, applied)
  local parts = {}
  for i = 1, 5 do
    if wanted[i] ~= applied[i] then
      parts[#parts + 1] = sensi.port_prefix .. INPUT_NAMES[i] .. " " .. wanted[i]
    end
  end
  return table.concat(parts, " ")
end

function sensi.apply_input()
  next_wanted()
  local cmd = sensi.input_command(sensi.wanted, sensi.applied)
  if cmd ~= "" then
    uae.write_config(cmd)
    sensi.applied = {sensi.wanted[1], sensi.wanted[2], sensi.wanted[3],
                     sensi.wanted[4], sensi.wanted[5]}
  end
end

-- Call once per vsync. Input goes first so a press lands in this frame.
function sensi.on_frame()
  sensi.frame = sensi.frame + 1
  sensi.apply_input()
  if sensi.sampling and #sensi.watch > 0 then
    local row = sensi.sample()
    sensi.latest = row
    if #sensi.history >= sensi.HISTORY_MAX then
      table.remove(sensi.history, 1)
      sensi.dropped = sensi.dropped + 1
    end
    sensi.history[#sensi.history + 1] = row
  end
end

-- Hook for this state. default.lua replaces it with one that also prints.
function on_uae_vsync()
  sensi.on_frame()
end

return sensi
