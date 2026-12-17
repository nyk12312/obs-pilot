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

Ten platforms through their official APIs: Twitch, YouTube, Kick, TikTok, Facebook, Instagram, Trovo, Restream, Owncast, Rumble.

1. `stream_setup` creates `~/.obs-pilot/apps.json` (readable only by the Windows user, outside the repo) and opens it in Notepad. The user fills the values `stream_platforms` lists per platform: client id + secret from the platform's developer console (OAuth platforms, redirect URL `http://localhost:3000/callback`), or server URL + token (Owncast), or the personal API URL (Rumble). Secrets never go through chat.
2. `stream_login(platform)` opens the consent page (OAuth) or checks the values (key platforms). Tokens go to `~/.obs-pilot/tokens.json`, refresh automatically, are never returned.
3. Use:

| | info | set_info | category search | stats | other | login |
|---|---|---|---|---|---|---|
| Twitch | live, title, category, tags, viewers | title, category, tags, language | yes | followers, subs | clip, marker, poll, `stream_api` | OAuth |
| YouTube | live broadcast, viewers | title, description, category, tags | yes | subscribers, views | upload video/Short (default private) | OAuth + PKCE |
| Kick | live, title, category, tags, viewers | title, category, tags | yes | subs | `stream_api` | OAuth + PKCE |
| TikTok | no LIVE API | no LIVE API | - | followers, likes, videos | upload as draft to the app inbox | OAuth + PKCE |
| Facebook | Page live video, viewers | title, description | - | Page followers | `stream_api` | OAuth |
| Instagram | is live (read only) | no API | - | followers, posts | `stream_api` | OAuth (Facebook app) |
| Trovo | live, title, category, viewers | title, category, language | yes | followers, subs | `stream_api` | OAuth |
| Restream | channels, enabled, titles | title, description on all enabled channels | - | - | `stream_api` | OAuth |
| Owncast | live, title, tags, viewers | title | - | viewers | `stream_api` | server URL + access token |
| Rumble | live, title, viewers, recent chat | read only | - | followers | - | personal API URL |

`stream_set_info(platforms="all", ...)` sets every connected platform in one call; `stream_info`, `stream_stats` the same. `stream_api` makes any other call within the granted scopes.

Scopes are for stream work only: no private data (email, whispers, DMs), no account-critical rights (stream key, mods/editors, bans, deleting videos), nothing that speaks as the owner (chat, announcements, public posts). `stream_logout` revokes. Posting publicly only on the owner's word.

Not included: X (Livestream API exists, but scopes and access tier are not public enough to build against), LinkedIn Live (approved partners only), DLive and Bilibili (no official API).

## Files

`server.py` MCP server · `platforms/` streaming-platform APIs · `bridge.lua` in-OBS executor · `lib.lua` hotkeys/docks via FFI · `ui.py` UI Automation · `docks.py` Qt dock layout builder · `setup.py` installer

MIT
