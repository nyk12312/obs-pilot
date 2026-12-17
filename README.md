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
- Streaming accounts in OBS itself (Settings > Stream) stay the user's; the platform tools below use their own login.

## Agent: streaming platforms

Twitch, YouTube, Kick, TikTok, Facebook through their official APIs.

1. `stream_setup` creates `~/.obs-pilot/apps.json` (user-only, outside the repo) and opens it in Notepad. The user registers an app in each platform's developer console (`stream_platforms` lists the URLs), sets the redirect URL `http://localhost:3000/callback`, and pastes client id + secret into the file. Secrets never go through chat.
2. `stream_login(platform)` opens the consent page; the user approves. Token stored in `~/.obs-pilot/tokens.json`, refreshed automatically, never returned.
3. Use:

| Tool | Twitch | YouTube | Kick | TikTok | Facebook |
|---|---|---|---|---|---|
| `stream_info` live, title, category, tags, viewers | yes | yes (broadcast) | yes | no API | yes (Page live) |
| `stream_set_info` title, category, tags, language | all | title, category, tags, description | title, category, tags | no API | title, description |
| `stream_category_search` | yes | yes | yes | - | - |
| `stream_stats` | followers, subs | subscribers, views | subs | followers, likes | Page followers |
| `stream_clip`, `stream_marker`, `stream_poll` | yes | - | - | - | - |
| `stream_upload` | - | video/Short (default private) | - | draft to the app inbox | - |
| `stream_api` raw call within granted scopes | yes | yes | yes | yes | yes |

Scopes are chosen for stream work only: no private data (email, whispers, DMs), no account-critical rights (stream key, mods/editors, bans, deleting videos), nothing that speaks as the owner (chat, announcements, public posts). `stream_logout` revokes. Posting publicly only on the owner's word.

## Files

`server.py` MCP server · `platforms/` streaming-platform APIs · `bridge.lua` in-OBS executor · `lib.lua` hotkeys/docks via FFI · `ui.py` UI Automation · `docks.py` Qt dock layout builder · `setup.py` installer

MIT
