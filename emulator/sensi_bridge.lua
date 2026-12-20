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

sensi.VERSION = 4
-- UAE input event prefix for Amiga game port 1, where player 1's joystick
-- sits (inputevents.def: JOY2_* events are port 1).
sensi.port_prefix = sensi.port_prefix or "JOY2_"
sensi.HISTORY_MAX = 500 -- frames kept for drain(), 10 s at 50 Hz PAL

sensi.watch = {}        -- list of {name=, addr=, type=, ptr=}; ptr set: addr is an offset
sensi.frame = 0         -- vsyncs seen by this Lua state since load
sensi.latest = nil      -- last sampled row (array of numbers, frame first)
sensi.history = {}      -- rows not yet drained
sensi.dropped = 0       -- rows lost because history was full
sensi.wanted = {0, 0, 0, 0, 0}   -- up, down, left, right, fire as 0/1
sensi.applied = {0, 0, 0, 0, 0}  -- what the emulator was last told
sensi.queue = {}        -- timed input steps: {u, d, l, r, f, frames}
sensi.queue_active = false
sensi.staged = {}       -- steps waiting for load_state_staged to start them
sensi.queue_start = nil -- frame the first step of a staged queue ran
sensi.resend = 0        -- frames left in which every input is sent again
sensi.sampling = true
sensi.replay = {}       -- recorded input events: {frame, u, d, l, r, f, mouse}
sensi.replay_pos = 1    -- next event in sensi.replay
sensi.recorder = nil    -- open file while recording port 1 input
sensi.recorded = nil    -- last recorded {u, d, l, r, f, mouse}
-- Left mouse button (port 0 fire). Only replay drives it: the cracktro on
-- the cracked disk waits for a click before the game loads.
sensi.mouse_wanted = 0
sensi.mouse_applied = 0
sensi.MOUSE_EVENT = "JOY1_FIRE_BUTTON"  -- inputevents.def: Joy1 fire / mouse 1 left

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
-- "name 0xADDR type" per line, # for comments. "name *0xPTR+OFF type" (or
-- -OFF) reads at the long pointer stored at PTR plus OFF: the game allocates
-- player records per match, so they can only be found through a pointer.
-- Returns the entry count.
function sensi.parse_watch(text)
  local entries = {}
  for line in string.gmatch(text, "[^\n]+") do
    local body = string.gsub(line, "#.*$", "")
    local name, addr, kind = string.match(body, "^%s*(%S+)%s+(%S+)%s+(%S+)%s*$")
    if name then
      if not TYPES[kind] then error("bad type on line: " .. line) end
      local ptr, sign, off = string.match(addr, "^%*(0[xX]%x+)([+-])(%d+)$")
      if ptr then
        local o = tonumber(off)
        if sign == "-" then o = -o end
        entries[#entries + 1] = {name = name, ptr = tonumber(ptr), addr = o, type = kind}
      else
        local n = tonumber(addr)
        if n == nil then error("bad address on line: " .. line) end
        entries[#entries + 1] = {name = name, addr = n, type = kind}
      end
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
    if e.ptr then
      -- A null pointer (no controlled player, say) reads as 0, not low memory.
      local base = sensi.read(e.ptr, "u32") % 16777216
      if base == 0 then row[i + 1] = 0 else row[i + 1] = sensi.read(base + e.addr, e.type) end
    else
      row[i + 1] = sensi.read(e.addr, e.type)
    end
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
  if sensi.queue_start == nil then sensi.queue_start = sensi.frame end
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
  if sensi.resend > 0 then
    -- A restore may land a frame after it was asked for: keep resending so
    -- the restored machine cannot hold on to the stick it was saved with.
    sensi.applied = {-1, -1, -1, -1, -1}
    sensi.resend = sensi.resend - 1
  end
  local cmd = sensi.input_command(sensi.wanted, sensi.applied)
  if cmd ~= "" then
    uae.write_config(cmd)
    sensi.applied = {sensi.wanted[1], sensi.wanted[2], sensi.wanted[3],
                     sensi.wanted[4], sensi.wanted[5]}
  end
end

-- Save states (decision 0006). UAE's "statefile" option names the file that
-- quick save and quick restore use, and restores it on the next vsync if the
-- file already exists (cfgfile.cpp, cfgfile_parse_host). So loading is one
-- write_config line, and saving is: delete the old file, name it, quick save.
-- Paths must be absolute and hold no spaces or quotes: UAE's command line
-- parser splits on spaces, and quick save rewrites a " N.uss" suffix.
function sensi.state_command(path)
  path = tostring(path)
  if string.find(path, "[%s\"]") or not string.find(path, "%.uss$") then
    error("state path must end in .uss and hold no spaces or quotes: " .. path)
  end
  return "statefile " .. path
end

-- Forget what the emulator was told about the stick, so the next frame
-- sends every input again: a restored machine keeps the stick as it was
-- when the state was saved.
local function forget_applied()
  sensi.set_input(0, 0, 0, 0, 0)
  sensi.applied = {-1, -1, -1, -1, -1}
end

function sensi.load_state(path)
  local cmd = sensi.state_command(path)
  local f = io.open(path, "rb")
  if f == nil then error("no save state at " .. path) end
  f:close()
  forget_applied()
  uae.write_config(cmd)
  return "ok"
end

-- Steps for the next load_state_staged, which starts them in the same Lua
-- call as the restore. Pushing them after a restore instead would start them
-- whenever the telnet line arrived, which at warp speed is many frames late.
function sensi.stage(u, d, l, r, f, frames)
  local n = math.floor(tonumber(frames) or 0)
  if n < 1 then error("frames must be >= 1") end
  sensi.staged[#sensi.staged + 1] = {bit01(u), bit01(d), bit01(l), bit01(r), bit01(f), n}
  return #sensi.staged
end

function sensi.clear_stage()
  sensi.staged = {}
  return "ok"
end

sensi.RESEND_FRAMES = 3

-- Restore a state and start the staged steps from the next vsync. The frame
-- the first step ran is kept in sensi.queue_start, so the caller can line up
-- sampled rows with its own input timeline. Returns the step count.
function sensi.load_state_staged(path)
  local cmd = sensi.state_command(path)
  local f = io.open(path, "rb")
  if f == nil then error("no save state at " .. path) end
  f:close()
  forget_applied()
  sensi.queue = sensi.staged
  sensi.staged = {}
  sensi.queue_start = nil
  sensi.resend = sensi.RESEND_FRAMES
  uae.write_config(cmd)
  return #sensi.queue
end

-- Frame the current staged queue started on, or -1 before its first step.
function sensi.started()
  return sensi.queue_start or -1
end

-- Toggle warp speed (no frame limit), as FS-UAE's own warp key does: a
-- SPC_WARP press flips it (inputdevice.cpp, AKS_WARP), so callers must keep
-- count of what they turned on.
function sensi.toggle_warp()
  uae.write_config("SPC_WARP 1")
  return "ok"
end

function sensi.save_state(path)
  local cmd = sensi.state_command(path)
  os.remove(path)  -- an existing file would be restored, not overwritten
  uae.write_config(cmd)
  uae.write_config("SPC_STATESAVE 1")
  return "ok"
end

-- Copy memory to a file, big-endian as the 68000 sees it, so Python can
-- search a whole RAM region offline. Reads words, so start and length must be
-- even. Writes in chunks to keep the Lua stack small; the emulator stalls for
-- the length of the copy, which is fine between frames of a search.
function sensi.dump(path, start, length)
  start = math.floor(tonumber(start) or -1)
  length = math.floor(tonumber(length) or -1)
  if start < 0 or length <= 0 or start % 2 ~= 0 or length % 2 ~= 0 then
    error("dump needs an even start and a positive even length")
  end
  local f, err = io.open(path, "wb")
  if not f then error("cannot open dump file: " .. tostring(err)) end
  local addr = start
  local stop = start + length
  local CHUNK_BYTES = 4096
  while addr < stop do
    local bytes = {}
    local n = 0
    local last = math.min(stop, addr + CHUNK_BYTES)
    while addr < last do
      local w = peek16(addr)
      bytes[n + 1] = floor_div(w, 256)
      bytes[n + 2] = w % 256
      n = n + 2
      addr = addr + 2
    end
    f:write(string.char(table.unpack(bytes, 1, n)))
  end
  f:close()
  return length
end

local function bit_of(v, n)
  return floor_div(v, 2 ^ n) % 2
end

-- The joystick in game port 1 as the game sees it, whoever moves it (keyboard,
-- a real stick or this bridge): JOY1DAT for directions, CIA-A PRA bit 7
-- (active low) for fire. Returns u, d, l, r, f as 0/1.
function sensi.read_port1()
  local joy = uae.read_u16(0xDFF00C) or 0
  local pra = uae.read_u8(0xBFE001) or 255
  local right = bit_of(joy, 1)
  local left = bit_of(joy, 9)
  local down = (bit_of(joy, 1) + bit_of(joy, 0)) % 2
  local up = (bit_of(joy, 9) + bit_of(joy, 8)) % 2
  local fire = 1 - bit_of(pra, 7)
  return up, down, left, right, fire
end

-- Left mouse button in port 0: CIA-A PRA bit 6, active low. Returns 0/1.
function sensi.read_mouse_left()
  local pra = uae.read_u8(0xBFE001) or 255
  return 1 - bit_of(pra, 6)
end

-- Record port 1 input and the left mouse button to a file, one
-- "frame u d l r f mouse" line per change.
-- Frames count from this Lua state's load, so a recording made by default.lua
-- (loaded at emulator start) replays at the same moments after a cold boot.
function sensi.record_open(path)
  local f, err = io.open(path, "w")
  if not f then error("cannot open record file: " .. tostring(err)) end
  f:write("# frame up down left right fire mouse (frames from emulator start)\n")
  f:flush()
  sensi.recorder = f
  sensi.recorded = nil
  return "ok"
end

function sensi.record_frame()
  if sensi.recorder == nil then return end
  local now = {sensi.read_port1()}
  now[6] = sensi.read_mouse_left()
  local last = sensi.recorded
  local changed = last == nil
  if not changed then
    for i = 1, 6 do
      if now[i] ~= last[i] then changed = true end
    end
  end
  if changed then
    sensi.recorder:write(string.format("%d %d %d %d %d %d %d\n", sensi.frame,
      now[1], now[2], now[3], now[4], now[5], now[6]))
    sensi.recorder:flush()
    sensi.recorded = now
  end
end

-- Parse a recording ("frame u d l r f [mouse]" lines, # comments) into
-- events. Mouse is optional so recordings from before it was added still load.
function sensi.parse_replay(text)
  local events = {}
  local previous = -1
  for line in string.gmatch(text, "[^\n]+") do
    local body = string.gsub(line, "#.*$", "")
    if string.match(body, "%S") then
      local nums = {}
      for word in string.gmatch(body, "%S+") do nums[#nums + 1] = tonumber(word) end
      if #nums ~= 6 and #nums ~= 7 then error("bad replay line: " .. line) end
      if nums[1] == nil or nums[1] < previous then error("frames out of order: " .. line) end
      previous = nums[1]
      events[#events + 1] = {nums[1], bit01(nums[2]), bit01(nums[3]), bit01(nums[4]),
                             bit01(nums[5]), bit01(nums[6]), bit01(nums[7] or 0)}
    end
  end
  return events
end

function sensi.load_replay(path)
  local f, err = io.open(path, "r")
  if not f then error("cannot open replay file: " .. tostring(err)) end
  local text = f:read("*a")
  f:close()
  sensi.replay = sensi.parse_replay(text)
  sensi.replay_pos = 1
  return #sensi.replay
end

-- Events left to play; 0 once the replay has finished.
function sensi.replay_left()
  return #sensi.replay - sensi.replay_pos + 1
end

local function replay_step()
  while true do
    local ev = sensi.replay[sensi.replay_pos]
    if ev == nil or ev[1] > sensi.frame then return end
    sensi.wanted = {ev[2], ev[3], ev[4], ev[5], ev[6]}
    sensi.mouse_wanted = ev[7]
    sensi.replay_pos = sensi.replay_pos + 1
  end
end

local function apply_mouse()
  if sensi.mouse_wanted ~= sensi.mouse_applied then
    uae.write_config(sensi.MOUSE_EVENT .. " " .. sensi.mouse_wanted)
    sensi.mouse_applied = sensi.mouse_wanted
  end
end

-- Call once per vsync. Input goes first so a press lands in this frame.
function sensi.on_frame()
  sensi.frame = sensi.frame + 1
  replay_step()
  sensi.apply_input()
  apply_mouse()
  sensi.record_frame()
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
