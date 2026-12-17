from . import core
from .base import Platform
from .core import ApiError


class Rumble(Platform):
    """Rumble's Live Stream API: one personal URL with a key, read only."""
    name = "rumble"
    label = "Rumble"
    console = "https://rumble.com/account/livestream-api"
    key_auth = True
    app_fields = ["api_url"]
    scopes = ["read-only live stream data"]
    features = ["info", "stats"]
    notes = ("Read only: live status, title, viewers, followers, recent chat. Rumble has no write API. "
             "The raw response contains the stream key; obs-pilot strips it.")

    def _data(self):
        core.access(self)
        return core.http("GET", core.app(self.name, self.app_fields)["api_url"])

    def connect(self, app):
        d = core.http("GET", app["api_url"])
        if not isinstance(d, dict):
            raise ApiError("Rumble: api_url did not return JSON")
        return {"display_name": d.get("channel_name") or d.get("username")}

    def api(self, method, path, params=None, body=None, **kw):
        if method.upper() != "GET":
            raise ApiError("Rumble: read only")
        return core.mask(self._data())

    def get_info(self):
        d = self._data()
        live = [s for s in d.get("livestreams", []) if s.get("is_live")]
        s = live[0] if live else (d.get("livestreams") or [{}])[0]
        return {"live": bool(live), "title": s.get("title"), "viewers": s.get("watching_now", 0),
                "started_at": s.get("created_on"),
                "chat_recent": [m.get("text") for m in (s.get("chat") or {}).get("recent_messages", [])][-10:]}

    def stats(self):
        d = self._data()
        f = d.get("followers") or {}
        return {"followers": f.get("num_followers") if isinstance(f, dict) else f,
                "subscribers": (d.get("subscribers") or {}).get("num_subscribers")
                if isinstance(d.get("subscribers"), dict) else None}
