-- OBS MCP bridge: runs Lua sent by the obs-mcp server inside OBS, so the full
-- obslua / frontend API is reachable (what obs-websocket does not expose).
-- The server drops a file into bridge/cmd.lua; the result goes to bridge/result.txt.
obs = obslua

local dir = script_path() .. "bridge/"
local cmd_path = dir .. "cmd.lua"
local res_path = dir .. "result.txt"

-- Serialize plain Lua values (tables included) to JSON-like text.
function dump(v, depth)
    depth = depth or 0
    local t = type(v)
    if t == "table" then
        if depth > 6 then return '"<depth>"' end
        local parts, n = {}, 0
        for _ in pairs(v) do n = n + 1 end
        if n == #v then
            for _, x in ipairs(v) do parts[#parts + 1] = dump(x, depth + 1) end
            return "[" .. table.concat(parts, ",") .. "]"
        end
        for k, x in pairs(v) do
            parts[#parts + 1] = string.format("%q", tostring(k)) .. ":" .. dump(x, depth + 1)
        end
        return "{" .. table.concat(parts, ",") .. "}"
    elseif t == "string" then
        return string.format("%q", v)
    elseif t == "number" or t == "boolean" then
        return tostring(v)
    elseif t == "nil" then
        return "null"
    end
    return string.format("%q", tostring(v))
end

local function tick()
    local f = io.open(cmd_path, "r")
    if not f then return end
    local code = f:read("*a")
    f:close()
    os.remove(cmd_path)
    local id = code:match("^%-%- id: ([%w%-]+)") or "?"
    local chunk, err = loadstring(code)
    local ok, res
    if chunk then
        ok, res = pcall(chunk)
    else
        ok, res = false, err
    end
    local body = ok and dump(res) or tostring(res)
    local out = io.open(res_path .. ".tmp", "w")
    if not out then return end
    out:write(id .. "\n" .. (ok and "ok" or "error") .. "\n" .. body)
    out:close()
    os.remove(res_path)
    os.rename(res_path .. ".tmp", res_path)
end

function script_description()
    return "OBS MCP bridge. Executes Lua from the local obs-mcp server (bridge/cmd.lua)."
end

function script_load(settings)
    os.remove(cmd_path)
    obs.timer_add(tick, 150)
end
