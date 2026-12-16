-- default.lua: startup script for FS-UAE 3.1.66 with the tetracorp Lua patch.
--
-- SPDX-License-Identifier: GPL-2.0-or-later
--
-- FS-UAE runs this once at startup, either because it is default.lua in the
-- working directory or because the launcher passes --uae_lua=<this file>.
-- It samples every address in the RAM watch file each frame and prints a
-- line to stdout, so you can compare values with the screen (milestone 1).
--
-- This state cannot hear the Python client: the Lua shell gets its own state.
-- Python loads sensi_bridge.lua into the shell state for input and reads.
--
-- Environment (all optional):
--   SENSI_WATCH        watch file, "name 0xADDR type" per line
--                      (default: ../runs/ram_watch.txt next to this file)
--   SENSI_PRINT_EVERY  print every N frames; 0 turns printing off (default 1)
--   SENSI_PRINT_NAMES  comma-separated names to print (default ball.x,ball.y)
--   SENSI_RECORD       write port 1 joystick changes here, frames from start
--   SENSI_REPLAY       play a recording made with SENSI_RECORD from start
--
-- Recording and replay live here, not in the shell state, because this state
-- loads before the first frame: its frame numbers mean the same moment on
-- every cold boot, which a telnet connection made later cannot promise.

local function script_dir()
  local src = debug.getinfo(1, "S").source
  if string.sub(src, 1, 1) == "@" then src = string.sub(src, 2) end
  local dir = string.match(src, "^(.*)[/\\]")
  return dir or "."
end

local here = script_dir()
dofile(here .. "/sensi_bridge.lua")
-- Nothing drains this state, so keep only the latest row.
sensi.HISTORY_MAX = 1

local watch_path = os.getenv("SENSI_WATCH") or (here .. "/../runs/ram_watch.txt")
local print_every = tonumber(os.getenv("SENSI_PRINT_EVERY") or "1") or 1
local wanted_names = os.getenv("SENSI_PRINT_NAMES") or "ball.x,ball.y"

local ok, result = pcall(sensi.load_watch, watch_path)
if ok then
  print(string.format("sensi: watching %d addresses from %s", result, watch_path))
else
  print("sensi: no watch file, printing nothing: " .. tostring(result))
end

local replay_path = os.getenv("SENSI_REPLAY")
if replay_path and replay_path ~= "" then
  local n = sensi.load_replay(replay_path)
  print(string.format("sensi: replaying %d input events from %s", n, replay_path))
end
local record_path = os.getenv("SENSI_RECORD")
if record_path and record_path ~= "" then
  sensi.record_open(record_path)
  print("sensi: recording port 1 input to " .. record_path)
end

-- Column numbers (in a sampled row, frame is column 1) of the names to print.
local print_cols = {}
for name in string.gmatch(wanted_names, "[^,]+") do
  for i, e in ipairs(sensi.watch) do
    if e.name == name then print_cols[#print_cols + 1] = {name = name, col = i + 1} end
  end
end

function on_uae_vsync()
  sensi.on_frame()
  if print_every <= 0 or sensi.latest == nil or #print_cols == 0 then return end
  if sensi.frame % print_every ~= 0 then return end
  local parts = {string.format("frame=%d", sensi.frame)}
  for _, c in ipairs(print_cols) do
    parts[#parts + 1] = string.format("%s=%d", c.name, sensi.latest[c.col])
  end
  print("sensi: " .. table.concat(parts, " "))
end
