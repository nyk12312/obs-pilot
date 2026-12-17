"""OBS MCP server: exposes obs-websocket v5 to Claude.

The WebSocket password is read from OBS's own config.json, or from the
OBS_PASSWORD env var if set. It is never logged or returned.
"""
import base64
import ctypes
import json
import logging
import os
import re
import shutil
import struct
import subprocess
import sys
import time
import uuid
from pathlib import Path

import obsws_python as obs
from mcp.server.mcpserver import MCPServer

logging.getLogger("obsws_python").setLevel(logging.WARNING)

mcp = MCPServer("obs")

SHOT_DIR = Path(__file__).parent / "shots"
SHOT_DIR.mkdir(exist_ok=True)


def _config() -> dict:
    cfg = Path(os.environ["APPDATA"]) / "obs-studio" / "plugin_config" / "obs-websocket" / "config.json"
    return json.loads(cfg.read_text(encoding="utf-8"))


def _client() -> obs.ReqClient:
    cfg = _config()
    return obs.ReqClient(
        host=os.environ.get("OBS_HOST", "localhost"),
        port=int(os.environ.get("OBS_PORT", cfg.get("server_port", 4455))),
        password=os.environ.get("OBS_PASSWORD", cfg.get("server_password", "")),
        timeout=10,
    )


def _plain(resp) -> dict:
    """Turn a response object into a plain dict."""
    if resp is None:
        return {}
    if hasattr(resp, "attrs"):
        return {k: getattr(resp, k) for k in resp.attrs()}
    return {"result": str(resp)}


@mcp.tool()
def obs_request(request: str, data: dict | None = None) -> dict:
    """Send any obs-websocket v5 request by name (e.g. 'GetSceneList',
    'CreateInput', 'SetInputSettings', 'SetSceneItemTransform',
    'CreateSourceFilter', 'SetProfileParameter', 'StartStream').
    `data` is the request's JSON fields in camelCase, exactly as in the
    obs-websocket protocol docs. Covers everything the API supports."""
    cl = _client()
    try:
        return _plain(cl.send(request, data or None))
    finally:
        cl.disconnect()


@mcp.tool()
def obs_overview() -> dict:
    """Version, current profile, scene collection, scenes, inputs, stream/record state."""
    cl = _client()
    try:
        out = {
            "version": _plain(cl.get_version()),
            "profile": cl.get_profile_list().current_profile_name,
            "scene_collection": cl.get_scene_collection_list().current_scene_collection_name,
            "scenes": [s["sceneName"] for s in cl.get_scene_list().scenes],
            "current_scene": cl.get_current_program_scene().current_program_scene_name,
            "inputs": [
                {"name": i["inputName"], "kind": i["inputKind"]}
                for i in cl.get_input_list().inputs
            ],
            "stream": _plain(cl.get_stream_status()),
            "record": _plain(cl.get_record_status()),
        }
        return out
    finally:
        cl.disconnect()


@mcp.tool()
def obs_screenshot(source: str, width: int = 1280, height: int = 720) -> str:
    """Render a scene or source to a PNG and return its file path (to inspect the layout)."""
    cl = _client()
    try:
        r = cl.send(
            "GetSourceScreenshot",
            {
                "sourceName": source,
                "imageFormat": "png",
                "imageWidth": width,
                "imageHeight": height,
            },
        )
        b64 = r.image_data.split(",", 1)[-1]
        path = SHOT_DIR / f"{source.replace(' ', '_')}.png"
        path.write_bytes(base64.b64decode(b64))
        return str(path)
    finally:
        cl.disconnect()


@mcp.tool()
def obs_input_kinds() -> list:
    """Input kinds available in this OBS (for CreateInput)."""
    cl = _client()
    try:
        return cl.get_input_kind_list(False).input_kinds
    finally:
        cl.disconnect()


@mcp.tool()
def obs_input_defaults(kind: str) -> dict:
    """Default settings for an input kind."""
    cl = _client()
    try:
        return cl.get_input_default_settings(kind).default_input_settings
    finally:
        cl.disconnect()


@mcp.tool()
def obs_property_items(input_name: str, property_name: str) -> list:
    """List the choices of a list property of an input, e.g. the window list of a
    game/window capture or the device list of an audio input."""
    cl = _client()
    try:
        return cl.get_input_properties_list_property_items(input_name, property_name).property_items
    finally:
        cl.disconnect()


@mcp.tool()
def obs_batch(requests: list[dict]) -> list:
    """Send several requests over one connection, in order. Each item:
    {"request": "CreateInput", "data": {...}}. Stops at the first error and
    reports it in the last element."""
    cl = _client()
    out = []
    try:
        for item in requests:
            try:
                out.append(_plain(cl.send(item["request"], item.get("data") or None)))
            except Exception as e:  # report and stop
                out.append({"error": str(e), "request": item["request"]})
                break
        return out
    finally:
        cl.disconnect()


# ---------------------------------------------------------------------------
# Process control and config files (what the WebSocket API cannot reach)
# ---------------------------------------------------------------------------

OBS_DIR = Path(os.environ["APPDATA"]) / "obs-studio"
OBS_EXE = Path(os.environ.get("OBS_EXE", r"C:\Program Files\obs-studio\bin\64bit\obs64.exe"))
SECRET_KEYS = re.compile(
    r"(token|refreshtoken|password|bearer_token|server_password|\bkey\b|cookieid|uuid)", re.I
)
MASK = "***"


def _running() -> bool:
    out = subprocess.run(
        ["tasklist", "/FI", "IMAGENAME eq obs64.exe", "/NH"], capture_output=True, text=True
    ).stdout
    return "obs64.exe" in out


def _need_closed():
    if _running():
        raise RuntimeError("OBS is running and would overwrite this on exit. Call obs_quit first.")


def _resolve(relpath: str) -> Path:
    p = (OBS_DIR / relpath).resolve()
    if OBS_DIR.resolve() not in p.parents:
        raise ValueError("path must stay inside the obs-studio config folder")
    return p


def _backup(p: Path):
    if p.exists():
        bak = p.with_name(p.name + ".bak-mcp")
        if not bak.exists():
            shutil.copy2(p, bak)


def _mask_json(v):
    if isinstance(v, dict):
        return {
            k: (MASK if SECRET_KEYS.search(k) and isinstance(x, str) and x else _mask_json(x))
            for k, x in v.items()
        }
    if isinstance(v, list):
        return [_mask_json(x) for x in v]
    return v


def _read_text(p: Path) -> tuple[str, bool]:
    raw = p.read_bytes()
    bom = raw.startswith(b"\xef\xbb\xbf")
    return raw.decode("utf-8-sig"), bom


def _write_text(p: Path, text: str, bom: bool):
    _backup(p)
    p.write_bytes((b"\xef\xbb\xbf" if bom else b"") + text.encode("utf-8"))


@mcp.tool()
def obs_running() -> bool:
    """Whether OBS is currently running."""
    return _running()


@mcp.tool()
def obs_launch(args: list[str] | None = None) -> str:
    """Start OBS. Optional command-line args, e.g. ["--scene", "Live"],
    ["--profile", "X"], ["--collection", "Y"], ["--startreplaybuffer"],
    ["--minimize-to-tray"], ["--disable-shutdown-check"]."""
    if _running():
        return "already running"
    subprocess.Popen(
        [str(OBS_EXE), *(args or [])],
        cwd=str(OBS_EXE.parent),
        creationflags=subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP,
        close_fds=True,
    )
    for _ in range(40):
        time.sleep(0.5)
        try:
            _client().disconnect()
            return "started, websocket ready"
        except Exception:
            continue
    return "started, websocket not reachable yet"


@mcp.tool()
def obs_quit(wait_seconds: int = 20) -> str:
    """Ask OBS to close normally (no force). Refuses while streaming or recording."""
    if not _running():
        return "not running"
    try:
        cl = _client()
        try:
            if cl.get_stream_status().output_active or cl.get_record_status().output_active:
                return "refused: stream or recording is active"
        finally:
            cl.disconnect()
    except Exception:
        pass
    subprocess.run(["taskkill", "/IM", "obs64.exe"], capture_output=True)
    for _ in range(wait_seconds * 2):
        time.sleep(0.5)
        if not _running():
            return "closed"
    return "still running (a dialog may be open in OBS)"


@mcp.tool()
def obs_files() -> list:
    """List the files in the OBS config folder (profiles, scene collections, plugin config)."""
    skip = ("logs", "crashes", "profiler_data", "updates", "plugin_config\\obs-browser")
    out = []
    for p in OBS_DIR.rglob("*"):
        rel = str(p.relative_to(OBS_DIR))
        if p.is_file() and not rel.startswith(skip) and ".bak" not in p.name:
            out.append(rel)
    return out


@mcp.tool()
def obs_ini_get(relpath: str, section: str | None = None) -> dict:
    """Read an ini file (e.g. 'user.ini', 'global.ini',
    'basic/profiles/<name>/basic.ini'). Secrets are masked."""
    text, _ = _read_text(_resolve(relpath))
    data: dict = {}
    cur = None
    for line in text.splitlines():
        m = re.match(r"^\[(.+)\]$", line)
        if m:
            cur = m.group(1)
            data[cur] = {}
        elif "=" in line and cur is not None:
            k, v = line.split("=", 1)
            if SECRET_KEYS.search(k) and v:
                v = MASK
            elif len(v) > 400:
                v = v[:400] + "...(truncated)"
            data[cur][k] = v
    return data.get(section, {}) if section else data


@mcp.tool()
def obs_ini_set(relpath: str, section: str, key: str, value: str | None) -> str:
    """Set (or with value=None delete) one key in an ini file. OBS must be closed.
    Hotkeys live in 'basic/profiles/<name>/basic.ini' section 'Hotkeys', e.g.
    key 'OBSBasic.StartStreaming' value '{"bindings":[{"key":"OBS_KEY_F9"}]}',
    with optional "control"/"shift"/"alt": true per binding. A backup
    '<file>.bak-mcp' is kept from before the first change."""
    _need_closed()
    p = _resolve(relpath)
    text, bom = _read_text(p)
    lines = text.split("\n")
    start = end = None
    for i, line in enumerate(lines):
        if line.strip() == f"[{section}]":
            start = i
        elif start is not None and line.startswith("["):
            end = i
            break
    if start is None:
        if value is None:
            return "unchanged"
        if lines and lines[-1].strip():
            lines.append("")
        lines += [f"[{section}]", f"{key}={value}", ""]
    else:
        end = len(lines) if end is None else end
        hit = next((i for i in range(start + 1, end) if lines[i].split("=", 1)[0] == key), None)
        if hit is not None:
            if value is None:
                del lines[hit]
            else:
                lines[hit] = f"{key}={value}"
        elif value is not None:
            ins = end
            while ins > start + 1 and not lines[ins - 1].strip():
                ins -= 1
            lines.insert(ins, f"{key}={value}")
    _write_text(p, "\n".join(lines), bom)
    return "ok"


@mcp.tool()
def obs_json_get(relpath: str, path: list | None = None) -> object:
    """Read a JSON config file (scene collection 'basic/scenes/<name>.json',
    'basic/profiles/<name>/service.json', streamEncoder.json, ...), optionally
    only the value at `path` (list of keys / indexes). Secrets are masked."""
    v = json.loads(_read_text(_resolve(relpath))[0])
    for k in path or []:
        v = v[k]
    return _mask_json(v)


@mcp.tool()
def obs_json_set(relpath: str, path: list, value: object) -> str:
    """Set the value at `path` (list of keys / indexes) in a JSON config file,
    creating the file or missing objects if needed. OBS must be closed."""
    _need_closed()
    p = _resolve(relpath)
    bom = False
    root: object = {}
    if p.exists():
        text, bom = _read_text(p)
        root = json.loads(text)
    cur = root
    for k in path[:-1]:
        if isinstance(cur, dict) and k not in cur:
            cur[k] = {}
        cur = cur[k]
    cur[path[-1]] = value
    p.parent.mkdir(parents=True, exist_ok=True)
    _write_text(p, json.dumps(root, indent=4, ensure_ascii=False), bom)
    return "ok"


def _dock_names(blob_b64: str) -> list:
    b = base64.b64decode(blob_b64)
    names, i = [], 0
    while i < len(b) - 4:
        n = struct.unpack(">I", b[i : i + 4])[0]
        if 2 <= n <= 200 and n % 2 == 0 and i + 4 + n <= len(b):
            try:
                s = b[i + 4 : i + 4 + n].decode("utf-16-be")
            except UnicodeDecodeError:
                s = ""
            if re.fullmatch(r"[A-Za-z_0-9\-]+", s):
                names.append(s)
                i += 4 + n
                continue
        i += 1
    return names


def _ini_value(relpath: str, section: str, key: str) -> str | None:
    text, _ = _read_text(_resolve(relpath))
    cur = None
    for line in text.splitlines():
        m = re.match(r"^\[(.+)\]$", line)
        if m:
            cur = m.group(1)
        elif cur == section and line.split("=", 1)[0] == key:
            return line.split("=", 1)[1]
    return None


@mcp.tool()
def obs_dock_names() -> list:
    """Object names of all docks in the saved OBS window layout
    (scenesDock, sourcesDock, mixerDock, controlsDock, twitchChat, ...)."""
    names = _dock_names(_ini_value("user.ini", "BasicWindow", "DockState") or "")
    extra = _ini_value("user.ini", "BasicWindow", "ExtraBrowserDocks")
    return sorted(set(names)) + ([f"(custom browser docks: {extra})"] if extra else [])


@mcp.tool()
def obs_set_dock_layout(areas: dict, hidden: list[str] | None = None,
                        width: int = 1920, height: int = 1040) -> dict:
    """Rearrange the OBS window docks, live if OBS is running, else in the config.
    areas: {"left"|"right"|"top"|"bottom": {"size": px, "groups":
    [{"docks": ["twitchChat"], "size": px}, ...]}}. Docks in one group are tabbed.
    Left/right stack groups vertically, top/bottom side by side. Docks named in
    `hidden`, and any known dock not mentioned, are hidden (still in View > Docks)."""
    live = _running()
    used = {d for a in areas.values() for g in a["groups"] for d in g["docks"]}
    if live:
        current = base64.b64encode(bytes.fromhex(_lib("return obsmcp.dock_state()"))).decode()
    else:
        current = _ini_value("user.ini", "BasicWindow", "DockState") or ""
    known = set(_dock_names(current))
    hide = sorted((set(hidden or []) | known) - used)
    if live:
        spec = {"width": width, "height": height, "areas": areas, "hidden": hide,
                "side_docks": (_ini_value("user.ini", "BasicWindow", "SideDocks") or "true") == "true"}
        r = subprocess.run([sys.executable, str(Path(__file__).parent / "docks.py")],
                           input=json.dumps(spec), capture_output=True, text=True, timeout=60)
        if r.returncode != 0:
            raise RuntimeError(r.stderr[-800:])
        state_hex = base64.b64decode(r.stdout.strip().splitlines()[-1]).hex()
        ok = _lib(f'return obsmcp.restore_docks("{state_hex}")')
        return {"applied_live": ok, "visible": sorted(used), "hidden": hide}
    spec = {"width": width, "height": height, "areas": areas, "hidden": hide,
            "side_docks": (_ini_value("user.ini", "BasicWindow", "SideDocks") or "true") == "true"}
    r = subprocess.run([sys.executable, str(Path(__file__).parent / "docks.py")],
                       input=json.dumps(spec), capture_output=True, text=True, timeout=60)
    if r.returncode != 0:
        raise RuntimeError(r.stderr[-800:])
    state = r.stdout.strip().splitlines()[-1]
    obs_ini_set("user.ini", "BasicWindow", "DockState", state)
    written = ["user.ini"]
    # A connected Twitch account restores its own copy of the layout on startup.
    for prof in (OBS_DIR / "basic" / "profiles").iterdir():
        rel = f"basic/profiles/{prof.name}/basic.ini"
        if _ini_value(rel, "Twitch", "DockState") is not None:
            obs_ini_set(rel, "Twitch", "DockState", state)
            written.append(rel)
    return {"written": written, "visible": sorted(used), "hidden": hide}


BRIDGE_DIR = Path(__file__).parent / "bridge"
BRIDGE_LUA = Path(__file__).parent / "bridge.lua"


@mcp.tool()
def obs_lua(code: str, timeout: float = 10) -> object:
    """Run Lua inside the running OBS through the bridge script and return what
    the chunk returns. Globals: `obs` (obslua: full libobs + obs_frontend_* API)
    and `dump`. Use for anything obs-websocket has no request for. Example:
    'return obs.obs_frontend_get_current_scene_collection()'.
    Remember to release what you get (obs_source_release, source_list_release)."""
    BRIDGE_DIR.mkdir(exist_ok=True)
    rid = uuid.uuid4().hex
    res = BRIDGE_DIR / "result.txt"
    res.unlink(missing_ok=True)
    tmp = BRIDGE_DIR / "cmd.tmp"
    tmp.write_text(f"-- id: {rid}\n{code}\n", encoding="utf-8")
    os.replace(tmp, BRIDGE_DIR / "cmd.lua")
    end = time.time() + timeout
    while time.time() < end:
        time.sleep(0.1)
        if res.exists():
            got_id, status, body = res.read_text(encoding="utf-8").split("\n", 2)
            if got_id != rid:
                continue
            if status != "ok":
                raise RuntimeError(body)
            try:
                return json.loads(body)
            except json.JSONDecodeError:
                return body
    (BRIDGE_DIR / "cmd.lua").unlink(missing_ok=True)
    raise TimeoutError("no answer from the bridge. Is OBS running with bridge.lua loaded "
                       "(obs_install_bridge, then restart OBS)?")


@mcp.tool()
def obs_install_bridge() -> list:
    """Register bridge.lua in every scene collection (Tools > Scripts). OBS must be closed."""
    _need_closed()
    done = []
    path = str(BRIDGE_LUA).replace("\\", "/")
    for f in (OBS_DIR / "basic" / "scenes").glob("*.json"):
        rel = f"basic/scenes/{f.name}"
        scripts = json.loads(_read_text(f)[0]).get("modules", {}).get("scripts-tool", [])
        if not any(s.get("path") == path for s in scripts):
            obs_json_set(rel, ["modules", "scripts-tool"], scripts + [{"path": path, "settings": {}}])
            done.append(rel)
    return done


LIB_LUA = Path(__file__).parent / "lib.lua"


def _lib(code: str, timeout: float = 15) -> object:
    """Run Lua with lib.lua loaded (global `obsmcp`)."""
    path = str(LIB_LUA).replace("\\", "/")
    return obs_lua(f'dofile("{path}")\n{code}', timeout)


def _lua_combos(keys: list[dict]) -> str:
    parts = []
    for k in keys:
        name = k["key"]
        if not re.fullmatch(r"OBS_KEY_[A-Z0-9_]+", name):
            raise ValueError(f"bad key name {name!r} (expected e.g. OBS_KEY_F9, OBS_KEY_NUM1, OBS_KEY_M)")
        mods = "".join(f", {m}=true" for m in ("shift", "control", "alt", "command") if k.get(m))
        parts.append(f'{{key="{name}"{mods}}}')
    return "{" + ", ".join(parts) + "}"


@mcp.tool()
def obs_hotkeys(only_bound: bool = False, filter: str | None = None) -> list:
    """All hotkeys of the running OBS with their current key bindings:
    id, name, description, type (frontend/source/output/...), owner (source or
    output name), keys."""
    hk = _lib("return obsmcp.hotkeys()")
    if only_bound:
        hk = [h for h in hk if h["keys"]]
    if filter:
        f = filter.lower()
        hk = [h for h in hk if f in json.dumps(h, ensure_ascii=False).lower()]
    return hk


@mcp.tool()
def obs_hotkey_set(name: str, keys: list[dict], owner: str | None = None) -> dict:
    """Bind a hotkey immediately, without restarting OBS, and persist it.
    name: hotkey name from obs_hotkeys (e.g. 'OBSBasic.StartStreaming',
    'ReplayBuffer.Save', 'libobs.mute'); owner: source/output name when the
    name exists once per source. keys: [{"key": "OBS_KEY_F9", "control": true}],
    several entries = several bindings, [] = unbind."""
    matches = [h for h in _lib("return obsmcp.hotkeys()")
               if h["name"] == name and (owner is None or h.get("owner") == owner)]
    if len(matches) != 1:
        raise ValueError(f"{len(matches)} hotkeys match; candidates: "
                         f"{[(h['name'], h.get('owner')) for h in matches][:20]}")
    h = matches[0]
    _lib(f"return obsmcp.set_hotkey({h['id']}, {_lua_combos(keys)})")
    saved = [{k: v for k, v in b.items() if v} for b in keys]
    persisted = "scene collection (saved by OBS)"
    if h["type"] == "frontend":
        obs_request("SetProfileParameter", {"parameterCategory": "Hotkeys", "parameterName": name,
                                            "parameterValue": json.dumps({"bindings": saved})})
        persisted = "profile [Hotkeys]"
    elif h["type"] == "output" and name.startswith("ReplayBuffer."):
        cur = obs_request("GetProfileParameter", {"parameterCategory": "Hotkeys",
                                                  "parameterName": "ReplayBuffer"}).get("parameter_value")
        obj = json.loads(cur) if cur else {}
        obj[name] = saved
        obs_request("SetProfileParameter", {"parameterCategory": "Hotkeys", "parameterName": "ReplayBuffer",
                                            "parameterValue": json.dumps(obj)})
        persisted = "profile [Hotkeys]"
    elif h["type"] != "source":
        persisted = "live only (OBS stores this one when its Settings dialog is confirmed)"
    return {"hotkey": name, "owner": h.get("owner"), "keys": saved, "persisted": persisted}


# ---------------------------------------------------------------------------
# OBS windows and dialogs (Windows UI Automation, obs64.exe only)
# ---------------------------------------------------------------------------

def _ui(req: dict, timeout: int = 60) -> object:
    r = subprocess.run([sys.executable, str(Path(__file__).parent / "ui.py")],
                       input=json.dumps(req), capture_output=True, text=True, timeout=timeout,
                       encoding="utf-8")
    if r.returncode != 0:
        raise RuntimeError(r.stderr.strip().splitlines()[-1] if r.stderr.strip() else "ui.py failed")
    return json.loads(r.stdout.strip().splitlines()[-1])


@mcp.tool()
def obs_ui_windows() -> list:
    """Open OBS windows and dialogs (main window, Settings, properties, filters, message boxes)."""
    return _ui({"cmd": "windows"})


@mcp.tool()
def obs_ui_tree(window: str | None = None, max_depth: int = 8, filter: str | None = None) -> list:
    """Controls inside an OBS window (title substring; default main window):
    path, type, name, id, value/toggle/selected state. Use `filter` to search."""
    return _ui({"cmd": "tree", "window": window, "max_depth": max_depth, "filter": filter})


@mcp.tool()
def obs_ui_do(window: str | None, action: str, path: str | None = None, name: str | None = None,
              type: str | None = None, id: str | None = None, index: int = 0,
              value: object = None, target: str | None = None, wait: bool = True) -> object:
    """Operate one control in an OBS window. Address it by `path` from
    obs_ui_tree, or by name / type / id (+ index). Actions: invoke (press a
    button or menu item), toggle, check (value true/false), set_text,
    set_range, select (list item / settings page / tab; with value: choose that
    entry of a combo box), expand, collapse, focus, keys (value: list like
    ["DOWN", "ENTER", "text:abc"], posted to the OBS window only, no global
    input), close (target="window" closes the dialog), click_input and
    type_keys (real mouse/keyboard, last resort).
    Use wait=False for a control that opens a modal dialog (e.g. Settings):
    OBS only answers that call once the dialog is closed again."""
    req = {"cmd": "do", "window": window, "action": action, "path": path, "name": name,
           "type": type, "id": id, "index": index, "value": value, "target": target}
    if wait:
        return _ui(req)
    p = subprocess.Popen([sys.executable, str(Path(__file__).parent / "ui.py")],
                         stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         creationflags=subprocess.CREATE_NO_WINDOW)
    p.stdin.write(json.dumps(req).encode())
    p.stdin.close()
    return "sent"


@mcp.tool()
def obs_ui_screenshot(window: str | None = None) -> str:
    """Capture one OBS window or dialog (not the screen) to a PNG; returns the path."""
    name = re.sub(r"[^A-Za-z0-9]+", "_", window or "main")[:40]
    return _ui({"cmd": "shot", "window": window, "out": str(SHOT_DIR / f"ui_{name}.png")})


@mcp.tool()
def obs_elevated_copy(source_dir: str, dest_subdir: str = "") -> str:
    """Copy a folder into the OBS install folder (e.g. an unpacked plugin with
    obs-plugins/ and data/). Windows shows a UAC prompt the user must approve."""
    src = Path(source_dir).resolve()
    dst = (OBS_EXE.parents[2] / dest_subdir).resolve()
    if not src.is_dir():
        raise ValueError("source_dir is not a folder")
    if OBS_EXE.parents[2].resolve() not in (dst, *dst.parents):
        raise ValueError("destination must stay inside the OBS install folder")
    rc = ctypes.windll.shell32.ShellExecuteW(
        None, "runas", "robocopy.exe", f'"{src}" "{dst}" /E /NJH /NJS', None, 0)
    return "UAC prompt shown; copy runs after approval" if rc > 32 else f"not started (code {rc})"


try:
    from platforms import tools as _platform_tools
    _platform_tools.register(mcp)
except Exception as _e:  # OBS tools keep working if a platform module breaks
    logging.getLogger("obs-pilot").warning("platform tools not loaded: %s", _e)


if __name__ == "__main__":
    mcp.run()
