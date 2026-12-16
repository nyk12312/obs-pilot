# obs-pilot

Full control of OBS Studio for AI agents, as an MCP server. Windows, OBS 30+.

**User:** tell your agent

> yo, obs-pilot – lad runter und verbind dich
> *(yo, obs-pilot – download and connect)*

and paste this repo's URL. The agent does the rest.

## Agent: setup

Run, in order. Needs Python 3.10+, git, OBS Studio installed.

```
git clone https://github.com/nyk12312/obs-pilot
cd obs-pilot
python setup.py
```

`setup.py` installs the packages, enables obs-websocket (generated password, read from OBS's own config, never printed), loads `bridge.lua` into OBS, registers MCP server `obs` with Claude Code (user scope; other clients: it prints the JSON), restarts OBS and verifies. It closes OBS normally for the config changes and refuses while OBS streams or records. Then tell the user to restart the agent session so the `obs` tools load.

## Agent: usage

Four paths, pick the first that fits:

| Need | Tool |
|---|---|
| Anything obs-websocket v5 has (scenes, sources, filters, audio, transforms, stream, record, replay, settings via `SetProfileParameter`) | `obs_request`, `obs_batch` |
| Anything else in libobs / frontend API (groups, transitions, ...) | `obs_lua` (Lua runs inside OBS, `obs` = obslua) |
| Hotkeys, live, persisted | `obs_hotkeys`, `obs_hotkey_set` |
| Dock layout, live | `obs_set_dock_layout`, `obs_dock_names` |
| Dialogs (Settings, properties, filters, message boxes): read, toggle, select, type, press | `obs_ui_windows`, `obs_ui_tree`, `obs_ui_do`, `obs_ui_screenshot` |
| Config files (OBS closed) | `obs_ini_get/set`, `obs_json_get/set`, `obs_files` |
| Process | `obs_running`, `obs_launch`, `obs_quit` |
| Install into the OBS program folder (plugins), user approves UAC | `obs_elevated_copy` |
| Check your work | `obs_screenshot` (scene render), `obs_ui_screenshot` (window) |

Rules:
- Start with `obs_overview`. Read before you write.
- Settings dialog blocks OBS: open it with `obs_ui_do(..., wait=False)`, close it with OK/Abbrechen/Cancel.
- `obs_ui_do` `keys`/`select` post messages to the OBS window only; `click_input`/`type_keys` move the real mouse, last resort.
- Config edits keep a `<file>.bak-mcp` from before the first change. Secrets are masked in reads.
- Not possible: Twitch/YouTube account login (user does it in OBS).

## Files

`server.py` MCP server · `bridge.lua` in-OBS executor · `lib.lua` hotkeys/docks via FFI · `ui.py` UI Automation · `docks.py` Qt dock layout builder · `setup.py` installer

MIT
