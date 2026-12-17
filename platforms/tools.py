"""MCP tools for streaming platforms. Registered by server.py."""
import subprocess

from . import core
from .core import ApiError
from .facebook import Facebook
from .instagram import Instagram
from .kick import Kick
from .owncast import Owncast
from .restream import Restream
from .rumble import Rumble
from .tiktok import TikTok
from .trovo import Trovo
from .twitch import Twitch
from .youtube import YouTube

PLATFORMS = {p.name: p for p in (Twitch(), YouTube(), Kick(), TikTok(), Facebook(), Instagram(),
                                  Trovo(), Restream(), Owncast(), Rumble())}


def _one(name: str):
    p = PLATFORMS.get(name.lower())
    if not p:
        raise ApiError(f"unknown platform '{name}'. Known: {', '.join(PLATFORMS)}")
    return p


def _many(names) -> list:
    if names in (None, "all", ["all"]):
        return [p for p in PLATFORMS.values() if core.token(p.name)]
    if isinstance(names, str):
        names = [n.strip() for n in names.split(",")]
    return [_one(n) for n in names]


def _each(names, fn) -> dict:
    out = {}
    for p in _many(names):
        try:
            out[p.name] = core.mask(fn(p))
        except ApiError as e:
            out[p.name] = {"error": str(e)}
    return out or {"error": "no connected platform; see stream_platforms"}


def register(mcp):
    @mcp.tool()
    def stream_platforms() -> list:
        """Streaming platforms obs-pilot can drive (Twitch, YouTube, Kick, TikTok,
        Facebook, Instagram, Trovo, Restream, Owncast, Rumble): app configured?, connected account, granted scopes, features,
        limits. Start here."""
        apps = core._load(core.APPS)
        out = []
        for p in PLATFORMS.values():
            t = core.token(p.name) or {}
            a = apps.get(p.name) or {}
            out.append({"platform": p.name, "app_configured": all(a.get(f) for f in p.app_fields),
                        "needs": p.app_fields, "auth": "key" if p.key_auth else "oauth",
                        "connected": bool(t), "account": t.get("display_name") or t.get("login"),
                        "scopes": t.get("scope") or p.scopes, "features": p.features,
                        "developer_console": p.console, "notes": p.notes,
                        "login_pending": p.name in core._pending})
        return out

    @mcp.tool()
    def stream_setup(open_editor: bool = True) -> dict:
        """Create ~/.obs-pilot/apps.json (user-only file) with the empty values
        each platform needs (client id/secret, or server URL/key) and open it in Notepad for the owner to fill.
        Secrets never go through chat. Returns the redirect URL to register in
        every developer console."""
        path = core.apps_template(PLATFORMS.values())
        if open_editor:
            subprocess.Popen(["notepad.exe", str(path)])
        return {"file": str(path), "redirect_url": core.REDIRECT,
                "consoles": {p.name: p.console for p in PLATFORMS.values()}}

    @mcp.tool()
    def stream_login(platform: str, wait_seconds: int = 120) -> str:
        """Open the platform's consent page in the default browser; the owner
        approves; the token is stored locally (never returned)."""
        return core.start_login(_one(platform), wait_seconds)

    @mcp.tool()
    def stream_logout(platform: str) -> str:
        """Revoke the token at the platform (where supported) and delete it locally."""
        p = _one(platform)
        t = core.token(p.name)
        if not t:
            return f"{p.label}: not connected"
        try:
            p.revoke(core.app(p.name, p.app_fields), t)
        except ApiError as e:
            core.save_token(p.name, None)
            return f"{p.label}: deleted locally; revoke failed ({e})"
        core.save_token(p.name, None)
        return f"{p.label}: revoked and deleted"

    @mcp.tool()
    def stream_info(platforms: str = "all") -> dict:
        """Live status, title, category, tags, viewers per platform
        ("all" = every connected one, or "twitch,youtube")."""
        return _each(platforms, lambda p: p.get_info())

    @mcp.tool()
    def stream_set_info(platforms: str = "all", title: str | None = None,
                        category: str | None = None, tags: list[str] | None = None,
                        language: str | None = None, description: str | None = None) -> dict:
        """Set title / category (by name) / tags / language / description on one
        or several platforms in one call. Validates each platform's limits and
        returns the state read back afterwards."""
        return _each(platforms, lambda p: p.set_info(title=title, category=category, tags=tags,
                                                      language=language, description=description))

    @mcp.tool()
    def stream_category_search(platform: str, query: str) -> list:
        """Find a platform's category / game by name."""
        return _one(platform).search_category(query)

    @mcp.tool()
    def stream_stats(platforms: str = "all") -> dict:
        """Followers / subscribers / views per platform."""
        return _each(platforms, lambda p: p.stats())

    @mcp.tool()
    def stream_clip(platform: str = "twitch") -> dict:
        """Create a clip of the running stream (Twitch: last ~30 s)."""
        return core.mask(_one(platform).clip())

    @mcp.tool()
    def stream_marker(description: str = "", platform: str = "twitch") -> dict:
        """Set a stream marker (VOD timestamp) in the running stream."""
        return core.mask(_one(platform).marker(description))

    @mcp.tool()
    def stream_poll(title: str, choices: list[str], seconds: int = 120,
                    platform: str = "twitch") -> dict:
        """Start a native platform poll (Twitch: affiliate/partner only)."""
        return core.mask(_one(platform).poll(title, choices, seconds))

    @mcp.tool()
    def stream_upload(platform: str, path: str, title: str, description: str = "",
                      tags: list[str] | None = None, privacy: str = "private") -> dict:
        """Upload a video. YouTube: privacy private|unlisted|public (default
        private). TikTok: goes to the owner's TikTok inbox as a draft; the owner
        finishes and posts it in the app. Public posting only on the owner's word."""
        return core.mask(_one(platform).upload(path, title, description, tags, privacy))

    @mcp.tool()
    def stream_api(platform: str, method: str, path: str, params: dict | None = None,
                   body: dict | None = None) -> object:
        """Raw authenticated call to the platform's API for anything without a
        dedicated tool (path relative to the API base, e.g. Twitch '/predictions',
        YouTube '/liveBroadcasts', Kick '/channels'). Limited to the granted
        scopes. Secrets in responses are masked."""
        return core.mask(_one(platform).api(method, path, params, body))
