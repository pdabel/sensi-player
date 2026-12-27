-- step_bridge.lua: run the emulator in lockstep with Python, N frames at a time.
--
-- SPDX-License-Identifier: GPL-2.0-or-later
-- Runs inside FS-UAE, so it is GPL-2.0 like the emulator (see emulator/README.md).
--
-- Training needs the game to stand still while the policy thinks, and to run
-- flat out in between. on_uae_vsync() is called from the emulation thread, so
-- a blocking read inside it holds the whole machine. This script reads its
-- orders from one named pipe and answers on another (decision 0008). No Lua
-- shell is involved, and no change to the emulator.
--
-- Load it as the startup script (--uae_lua=<this file>). Environment:
--   SENSI_STEP_DIR  folder holding two named pipes: "orders" (Python to us)
--                   and "replies" (us to Python)
--   SENSI_WATCH     watch file, as for default.lua
--   SENSI_STEP_CONFIG  UAE options as "name value name value ...", set at the
--                   start and again after every restore, because a save state
--                   brings back the CPU timing options it was saved with
--
-- One order per line, one reply line each ("ok <frame>,<v1>,<v2>,..." or
-- "error <why>"):
--   S u d l r f n      hold this stick for n frames, then sample
--   L 0xADDR path      restore a save state, then sample; ADDR is a word of RAM
--                      this script overwrites first, to see the restore happen
--   C name value ...   set UAE options from the next frame, answer at once
--   W path             save a state; it is written while the next frames run
--   P addr value ...   write 16-bit words to RAM, answer at once (sensi.poke)
--   F                  answer "ok <number>", a checksum of all RAM; the same
--                      number some frames later means the machine is frozen
--   Q                  close the emulator
-- If Python goes away the pipe closes and the emulator exits with it, so a
-- crashed training run leaves no emulators behind.

local function script_dir()
  local src = debug.getinfo(1, "S").source
  if string.sub(src, 1, 1) == "@" then src = string.sub(src, 2) end
  return string.match(src, "^(.*)[/\\]") or "."
end

dofile(script_dir() .. "/sensi_bridge.lua")

step = {}
step.MARK = 0x7ABC           -- what an L order writes at ADDR before restoring
step.RESTORE_TIMEOUT = 250   -- frames to wait for a restore, 5 s at 50 Hz PAL
step.hold = 0                -- frames left before the next reply
step.restoring = nil         -- {addr=, left=} while waiting for a restore
step.orders = nil
step.replies = nil
step.config = os.getenv("SENSI_STEP_CONFIG") or ""

function step.quit()
  os.exit(true)
end

local function reply(text)
  step.replies:write(text, "\n")
  step.replies:flush()
end

local function reply_row()
  sensi.latest = sensi.sample()
  reply("ok " .. sensi.snapshot())
end

-- Opened on the first frame, not at load: the opens block until Python has
-- its end open, and the emulator is not fully set up while scripts load.
-- Python holds "replies" open already, then waits for us to open "orders".
function step.open(dir)
  step.replies = assert(io.open(dir .. "/replies", "w"))
  step.orders = assert(io.open(dir .. "/orders", "r"))
end

local function apply_config()
  if step.config ~= "" then uae.write_config(step.config) end
end

local function start_restore(addr, path)
  sensi.load_state(path)
  uae.write_u16(addr, step.MARK)
  step.restoring = {addr = addr, left = step.RESTORE_TIMEOUT}
end

-- Weighted by position, so values that swap places still change it. Takes tens
-- of milliseconds, so it is for checks at the start, not for every step.
function step.checksum()
  local sum = 0
  for _, start in ipairs({0x000000, 0xC00000}) do
    for addr = start, start + 0x7FFFE, 2 do
      sum = (sum * 31 + (uae.peek_u16(addr) or 0)) % 2147483647
    end
  end
  return sum
end

-- Carry out one order. Returns true if the machine should now run.
function step.obey(line)
  local u, d, l, r, f, n = string.match(line, "^S ([01]) ([01]) ([01]) ([01]) ([01]) (%d+)$")
  if u then
    n = tonumber(n)
    if n < 1 then error("frames must be >= 1") end
    sensi.set_input(tonumber(u), tonumber(d), tonumber(l), tonumber(r), tonumber(f))
    sensi.apply_input()
    step.hold = n
    return true
  end
  local addr, path = string.match(line, "^L (0[xX]%x+) (.+)$")
  if addr then
    start_restore(tonumber(addr), path)
    return true
  end
  local options = string.match(line, "^C (.+)$")
  if options then
    uae.write_config(options)
    reply("ok")
    return false
  end
  path = string.match(line, "^W (.+)$")
  if path then
    sensi.save_state(path)
    reply("ok")
    return false
  end
  local words = string.match(line, "^P ([%d ]+)$")
  if words then
    local args = {}
    for n in string.gmatch(words, "%d+") do args[#args + 1] = tonumber(n) end
    reply("ok " .. sensi.poke(table.unpack(args)))
    return false
  end
  if line == "F" then
    reply(string.format("ok %d", step.checksum()))
    return false
  end
  if line == "Q" then
    step.quit()
    return true
  end
  error("unknown order: " .. line)
end

local function wait_for_order()
  while true do
    local line = step.orders:read("*l")
    if line == nil then
      step.quit()
      return
    end
    local ok, result = pcall(step.obey, line)
    if ok and result then return end
    if not ok then reply("error " .. string.gsub(tostring(result), "\n", " ")) end
  end
end

local function restore_finished()
  local r = step.restoring
  if uae.peek_u16(r.addr) ~= step.MARK then
    step.restoring = nil
    -- The restored machine holds the stick as it was when the state was
    -- saved, so let go of everything again.
    sensi.applied = {-1, -1, -1, -1, -1}
    sensi.apply_input()
    apply_config()
    reply_row()
    return true
  end
  r.left = r.left - 1
  if r.left <= 0 then
    step.restoring = nil
    reply("error the save state was never restored")
    return true
  end
  return false
end

function step.on_frame()
  sensi.frame = sensi.frame + 1
  if step.orders == nil then
    sensi.load_watch(os.getenv("SENSI_WATCH"))
    step.open(os.getenv("SENSI_STEP_DIR"))
    apply_config()
    reply_row()
  elseif step.restoring then
    if not restore_finished() then return end
  else
    step.hold = step.hold - 1
    if step.hold > 0 then return end
    reply_row()
  end
  wait_for_order()
end

function on_uae_vsync()
  local ok, err = pcall(step.on_frame)
  if not ok then
    -- Python must not wait forever for a reply that will not come.
    print("sensi step: " .. tostring(err))
    step.quit()
  end
end
