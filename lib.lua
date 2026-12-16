-- Loaded on demand by the obs-mcp server through bridge.lua (dofile).
-- Gives live access to what neither obs-websocket nor obslua expose:
-- hotkey bindings, the Qt dock layout, and running code on the UI thread.
local ffi = require("ffi")
jit.off() -- FFI callbacks must not be entered from JIT-compiled code

if not __obsmcp_cdef_v1 then
    ffi.cdef [[
    typedef size_t obs_hotkey_id;
    typedef struct obs_hotkey obs_hotkey_t;
    typedef struct obs_hotkey_binding obs_hotkey_binding_t;
    typedef struct { uint32_t modifiers; int key; } obs_key_combination_t;
    typedef bool (*obs_hotkey_enum_func)(void *data, obs_hotkey_id id, obs_hotkey_t *key);
    typedef bool (*obs_hotkey_binding_enum_func)(void *data, size_t idx, obs_hotkey_binding_t *binding);
    void obs_enum_hotkeys(obs_hotkey_enum_func func, void *data);
    void obs_enum_hotkey_bindings(obs_hotkey_binding_enum_func func, void *data);
    const char *obs_hotkey_get_name(const obs_hotkey_t *key);
    const char *obs_hotkey_get_description(const obs_hotkey_t *key);
    obs_hotkey_id obs_hotkey_get_id(const obs_hotkey_t *key);
    int obs_hotkey_get_registerer_type(const obs_hotkey_t *key);
    void *obs_hotkey_get_registerer(const obs_hotkey_t *key);
    obs_key_combination_t obs_hotkey_binding_get_key_combination(obs_hotkey_binding_t *binding);
    obs_hotkey_id obs_hotkey_binding_get_hotkey_id(obs_hotkey_binding_t *binding);
    void obs_hotkey_load_bindings(obs_hotkey_id id, obs_key_combination_t *combinations, size_t num);
    int obs_key_from_name(const char *name);
    const char *obs_key_to_name(int key);

    void *obs_weak_source_get_source(void *weak);
    const char *obs_source_get_name(const void *source);
    void obs_source_release(void *source);
    void *obs_weak_output_get_output(void *weak);
    const char *obs_output_get_name(const void *output);
    void obs_output_release(void *output);

    typedef void (*obs_task_t)(void *param);
    void obs_queue_task(int type, obs_task_t task, void *param, bool wait);
    void *obs_frontend_get_main_window(void);

    typedef struct { void *d; const char *ptr; int64_t size; } obsmcp_qba;
    void *obsmcp_qba_ctor(obsmcp_qba *self, const char *data, int64_t size) __asm__("??0QByteArray@@QEAA@PEBD_J@Z");
    void obsmcp_qba_dtor(obsmcp_qba *self) __asm__("??1QByteArray@@QEAA@XZ");
    bool obsmcp_restore(void *self, const obsmcp_qba *state, int version) __asm__("?restoreState@QMainWindow@@QEAA_NAEBVQByteArray@@H@Z");
    obsmcp_qba *obsmcp_save(void *self, obsmcp_qba *ret, int version) __asm__("?saveState@QMainWindow@@QEBA?AVQByteArray@@H@Z");
    ]]
    __obsmcp_cdef_v1 = true
end

local C = ffi.load("obs")
local F = ffi.load("obs-frontend-api")
local QC = ffi.load("Qt6Core")
local QW = ffi.load("Qt6Widgets")

local M = {}
local TYPES = { [0] = "frontend", "source", "output", "encoder", "service" }
local MODS = { shift = 2, control = 4, alt = 8, command = 128 }

local function str(p)
    if p == nil then return nil end
    return ffi.string(p)
end

-- Run fn on the OBS UI thread and wait for it (Qt calls must happen there).
function M.ui(fn)
    local res, err
    local cb = ffi.cast("obs_task_t", function(_)
        local ok, r = pcall(fn)
        if ok then res = r else err = r end
    end)
    C.obs_queue_task(0, cb, nil, true)
    cb:free()
    if err then error(err) end
    return res
end

function M.hotkeys()
    local out, byid = {}, {}
    local cb = ffi.cast("obs_hotkey_enum_func", function(_, id, key)
        local t = tonumber(C.obs_hotkey_get_registerer_type(key))
        local e = {
            id = tonumber(id),
            name = str(C.obs_hotkey_get_name(key)),
            description = str(C.obs_hotkey_get_description(key)),
            type = TYPES[t] or tostring(t),
            keys = {},
        }
        local weak = C.obs_hotkey_get_registerer(key)
        if weak ~= nil and t == 1 then
            local s = C.obs_weak_source_get_source(weak)
            if s ~= nil then e.owner = str(C.obs_source_get_name(s)); C.obs_source_release(s) end
        elseif weak ~= nil and t == 2 then
            local o = C.obs_weak_output_get_output(weak)
            if o ~= nil then e.owner = str(C.obs_output_get_name(o)); C.obs_output_release(o) end
        end
        out[#out + 1] = e
        byid[e.id] = e
        return true
    end)
    C.obs_enum_hotkeys(cb, nil)
    cb:free()
    local cb2 = ffi.cast("obs_hotkey_binding_enum_func", function(_, _, b)
        local e = byid[tonumber(C.obs_hotkey_binding_get_hotkey_id(b))]
        if e then
            local combo = C.obs_hotkey_binding_get_key_combination(b)
            local k = { key = str(C.obs_key_to_name(combo.key)) }
            for name, bit in pairs(MODS) do
                if math.floor(combo.modifiers / bit) % 2 == 1 then k[name] = true end
            end
            e.keys[#e.keys + 1] = k
        end
        return true
    end)
    C.obs_enum_hotkey_bindings(cb2, nil)
    cb2:free()
    return out
end

-- combos: { {key="OBS_KEY_F9", control=true}, ... }; empty list clears the binding.
function M.set_hotkey(id, combos)
    local n = #combos
    local arr = ffi.new("obs_key_combination_t[?]", math.max(n, 1))
    for i, c in ipairs(combos) do
        local key = C.obs_key_from_name(c.key)
        if key == 0 then error("unknown key name: " .. tostring(c.key)) end
        local m = 0
        for name, bit in pairs(MODS) do if c[name] then m = m + bit end end
        arr[i - 1].key = key
        arr[i - 1].modifiers = m
    end
    C.obs_hotkey_load_bindings(id, arr, n)
    return true
end

local function tohex(s)
    return (s:gsub(".", function(c) return string.format("%02x", c:byte()) end))
end

local function fromhex(h)
    return (h:gsub("%x%x", function(x) return string.char(tonumber(x, 16)) end))
end

-- Current dock layout of the main window as hex of QMainWindow::saveState().
function M.dock_state()
    return M.ui(function()
        local win = F.obs_frontend_get_main_window()
        local ba = ffi.new("obsmcp_qba")
        QW.obsmcp_save(win, ba, 0)
        local s = ffi.string(ba.ptr, ba.size)
        QC.obsmcp_qba_dtor(ba)
        return tohex(s)
    end)
end

-- Apply a dock layout (hex of a saveState blob) to the running main window.
function M.restore_docks(hex)
    local bytes = fromhex(hex)
    return M.ui(function()
        local win = F.obs_frontend_get_main_window()
        local ba = ffi.new("obsmcp_qba")
        QC.obsmcp_qba_ctor(ba, bytes, #bytes)
        local ok = QW.obsmcp_restore(win, ba, 0)
        QC.obsmcp_qba_dtor(ba)
        return ok
    end)
end

obsmcp = M
return true
