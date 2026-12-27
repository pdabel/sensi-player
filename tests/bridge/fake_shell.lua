-- A stand-in for the FS-UAE Lua shell, run under a stock lua5.2 for tests.
-- Same wire protocol as libfsemu/src/emu/lua_shell.c: greeting, "> " prompt,
-- "=expr" means "return expr", errors come back as "ERROR: ...".
-- Fake memory is a table; tick(n) runs on_uae_vsync n times like n frames.
mem = {}
writes = {}
uae = {
  peek_u16 = function(a) return mem[a] or 0 end,
  write_u16 = function(a, v) mem[a] = v end,
  write_config = function(s) writes[#writes + 1] = s; return "" end,
}
function tick(n) for _ = 1, n do if on_uae_vsync then on_uae_vsync() end end end

local out = io.stdout
print = function(...)
  local parts = {}
  for i = 1, select("#", ...) do parts[i] = tostring(select(i, ...)) end
  out:write(table.concat(parts, "\t"), "\r\n")
end

out:write("FS-UAE 3.1.66 Lua 5.2\r\n> ")
out:flush()
for line in io.stdin:lines() do
  line = string.gsub(line, "\r$", "")
  if string.sub(line, 1, 1) == "=" then line = "return " .. string.sub(line, 2) end
  local chunk, err = load(line, "=shell")
  if not chunk then
    out:write("ERROR: ", err, "\r\n")
  else
    local res = table.pack(pcall(chunk))
    if not res[1] then
      out:write("ERROR: ", tostring(res[2]), "\r\n")
    elseif res.n > 1 then
      print(table.unpack(res, 2, res.n))
    end
  end
  if line == "quit()" then break end
  out:write("> ")
  out:flush()
end
